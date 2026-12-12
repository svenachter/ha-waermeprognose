"""Umschichtung BHKW-Speicher → WP-Speicher: Regellogik nach HEMS_Umschichtung_Spezifikation (09.12.2026).

Reine Logik ohne Home-Assistant-Zugriff. ``step()`` wird alle 30–60 s aufgerufen und liefert,
ob die Pumpe laufen soll, in welchem Modus und warum. Abschnittsnummern beziehen sich auf die
Spezifikation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

FREIGABE = ("Aus", "Nur WW", "WW + HZ", "WW + HZ + Verdrängung")
# "Manuell": die App rechnet wie bei "Aus", schaltet aber nichts (Handbetrieb über das Dashboard).
MANUELL = "Manuell"


@dataclass
class Params:
    # §4 Modus WW
    ww_bhkw_on: float = 57.0          # BHKW oben ausreichend warm: EIN ≥
    ww_bhkw_off: float = 54.0         # AUS <
    ww_start_below: float = 46.0      # Warmwasserzone <
    ww_done: float = 58.0             # Warmwasserzone ≥ → fertig
    ww_heizzone_stop: float = 38.0    # Heizzone > → Wärme rutscht nach unten
    ww_min_run_min: float = 10
    ww_max_run_min: float = 45
    ww_min_pause_min: float = 10
    # §5 Modus HZ
    hz_offset_k: float = 3.0          # HZ_Ziel = max(Soll-VL) − Offset
    hz_band_k: float = 1.0            # EIN < Ziel − Band, AUS > Ziel + Band
    hz_reserve_on: float = 58.0       # puffer_mitte_oben EIN ≥
    hz_reserve_off: float = 55.0      # AUS <
    hz_reserve_off_planned: float = 50.0   # §6: Fahrplan-Start in ≤ 2 h
    hz_feed_dt_min_k: float = 15.0    # Einspeisung − Heizzone ≥, geprüft nach
    hz_feed_check_min: float = 6
    hz_return_start_max: float = 31.0
    hz_return_stop: float = 32.0
    hz_min_run_min: float = 10
    hz_min_pause_min: float = 5
    hz_states: tuple[str, ...] = ("CH", "DEFROST")
    # §5 Betriebspunkt B (Verdrängung)
    b_target_raise_k: float = 3.0
    b_return_stop: float = 35.0
    # beide Modi
    max_continuous_min: float = 110    # danach 5 min Pause erzwingen (HA stoppt hart bei 120)
    forced_pause_min: float = 5
    ok_errors: tuple[int, ...] = (0, 72)
    flow_m3h: float = 0.3
    # §3 WW-Soll der Lambda
    ww_soll_bhkw: float = 45.0
    ww_soll_normal: float = 52.0


@dataclass
class Inputs:
    freigabe: str = "WW + HZ"
    kill: bool = False
    pump_connected: bool | None = None
    pump_on: bool | None = None
    feed_temp: float | None = None          # Pumpe Wassertemperatur
    bhkw_top: float | None = None           # sensor.bhkw_br18_puffer_oben
    reserve_temp: float | None = None       # sensor.puffer_mitte_oben
    bhkw_running: bool = False
    bhkw_full: bool = False                 # Leistungsbegrenzung Rücklauf
    bhkw_start_planned: bool = False        # Fahrplan-Start in den nächsten 2 h (PROPENS)
    ww_zone: float | None = None
    heizzone: float | None = None
    wp_return: float | None = None
    wp_state: str | None = None
    wp_error: int | None = None
    hc_targets: list[float] = field(default_factory=list)
    pv_surplus: bool = False


@dataclass
class State:
    mode: str | None = None                 # "WW" | "HZ" | None
    mode_since: datetime | None = None
    on_since: datetime | None = None        # Pumpe durchgehend an seit
    stopped_at: datetime | None = None
    pause_until: datetime | None = None
    bhkw_ww_ok: bool = False
    reserve_ok: bool = False
    ww_vorrang: bool = False                # §3: BHKW-Vorrang → WW-Soll 45 °C


@dataclass
class Decision:
    pump: bool
    mode: str | None
    reason: str
    betriebspunkt: str | None = None        # "A" | "B"
    ww_soll: float = 52.0
    hz_target: float | None = None
    changed: bool = False
    info: dict = field(default_factory=dict)


def _min(a: datetime | None, b: datetime) -> float:
    return (b - a).total_seconds() / 60 if a else 1e9


def _hyst(cur: bool, value: float | None, on: float, off: float) -> bool:
    if value is None:
        return False
    if value >= on:
        return True
    if value < off:
        return False
    return cur


def _fmt(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def step(inp: Inputs, st: State, p: Params, now: datetime) -> Decision:
    """Ein Regelschritt. Verändert ``st`` und gibt die Entscheidung zurück."""
    was_on, was_mode = st.mode is not None, st.mode

    # ---- Hysteresen
    st.bhkw_ww_ok = _hyst(st.bhkw_ww_ok, inp.bhkw_top, p.ww_bhkw_on, p.ww_bhkw_off)
    res_off = p.hz_reserve_off_planned if inp.bhkw_start_planned else p.hz_reserve_off
    res_on = res_off + (p.hz_reserve_on - p.hz_reserve_off)
    st.reserve_ok = _hyst(st.reserve_ok, inp.reserve_temp, res_on, res_off)
    st.ww_vorrang = _hyst(st.ww_vorrang, inp.bhkw_top, p.ww_bhkw_on, p.ww_bhkw_off)

    freigabe = inp.freigabe if inp.freigabe in FREIGABE else "Aus"
    if inp.kill:
        freigabe = "Aus"
    allow_ww = freigabe != "Aus"
    allow_hz = freigabe in ("WW + HZ", "WW + HZ + Verdrängung")
    b_ok = freigabe == "WW + HZ + Verdrängung" and (inp.bhkw_running or inp.bhkw_full)
    bp = "B" if b_ok else "A"

    ww_soll = p.ww_soll_bhkw if (st.ww_vorrang and inp.pump_connected and allow_ww) else p.ww_soll_normal

    hz_target = None
    if inp.hc_targets:
        hz_target = max(inp.hc_targets) - p.hz_offset_k + (p.b_target_raise_k if b_ok else 0.0)
    ret_stop = p.b_return_stop if b_ok else p.hz_return_stop
    ret_start = ret_stop - (p.hz_return_stop - p.hz_return_start_max)

    # ---- gemeinsame Freigabe (§4)
    blockers = []
    if freigabe == "Aus":
        blockers.append("Kill-Switch" if inp.kill else "Freigabe Aus")
    if not inp.pump_connected:
        blockers.append("Pumpe nicht verbunden")
    if inp.wp_state is None:
        blockers.append("WP-Betrieb unbekannt")
    elif inp.wp_state == "DHW":
        blockers.append("WP lädt Warmwasser")
    if inp.wp_error is None or inp.wp_error not in p.ok_errors:
        blockers.append(f"WP-Fehler {inp.wp_error}")
    common_ok = not blockers

    missing_ww = [n for n, v in (("BHKW oben", inp.bhkw_top), ("Warmwasserzone", inp.ww_zone),
                                 ("Heizzone", inp.heizzone)) if v is None]
    missing_hz = [n for n, v in (("Heizzone", inp.heizzone), ("WP-Rücklauf", inp.wp_return),
                                 ("Puffer Mitte oben", inp.reserve_temp),
                                 ("Vorlauf-Soll", hz_target)) if v is None]

    def stop(reason: str, pause_min: float = 0.0) -> Decision:
        st.mode, st.mode_since, st.on_since = None, None, None
        st.stopped_at = now
        if pause_min:
            st.pause_until = now + timedelta(minutes=pause_min)
        return Decision(False, None, reason, None, ww_soll, hz_target, was_on)

    def run(mode: str, reason: str) -> Decision:
        changed = st.mode != mode
        if st.mode is None:
            st.on_since = now
        if changed:
            st.mode_since = now
        st.mode = mode
        return Decision(True, mode, reason, bp if mode == "HZ" else None, ww_soll, hz_target,
                        changed or not was_on)

    info = {"freigabe": freigabe, "blocker": blockers, "bhkw_ww_ok": st.bhkw_ww_ok,
            "reserve_ok": st.reserve_ok, "reserve_off": res_off, "ret_stop": ret_stop,
            "pv_surplus": inp.pv_surplus}

    def done(d: Decision) -> Decision:
        d.info = {**info, **d.info}
        if d.pump and st.on_since:
            d.info["laufzeit_min"] = round(_min(st.on_since, now), 1)
        return d

    on_min = _min(st.on_since, now)
    mode_min = _min(st.mode_since, now)

    # ---- läuft: Stoppregeln
    if was_on:
        if not common_ok:
            return done(stop(blockers[0]))
        if on_min >= p.max_continuous_min:
            return done(stop(f"{p.max_continuous_min:.0f} min Dauerlauf, Pause erzwungen", p.forced_pause_min))
        ww_start = (st.bhkw_ww_ok and not inp.pv_surplus and not missing_ww and
                    (inp.ww_zone < p.ww_start_below or (inp.bhkw_running and inp.bhkw_full)))
        if was_mode == "HZ":
            if not allow_hz:
                return done(stop("Freigabe HZ entfällt"))
            if missing_hz:
                return done(stop(f"Messwert fehlt: {missing_hz[0]}"))
            if inp.wp_return > ret_stop:
                return done(stop(f"WP-Rücklauf {_fmt(inp.wp_return)} °C > {_fmt(ret_stop)} °C"))
            if not inp.bhkw_running and not st.reserve_ok:
                return done(stop(f"BHKW-Reserve erschöpft (Mitte oben {_fmt(inp.reserve_temp)} °C)"))
            if inp.pv_surplus:
                return done(stop("PV-Überschuss"))
            if not b_ok and inp.wp_state not in p.hz_states:
                return done(stop(f"WP nicht im Heizbetrieb ({inp.wp_state})"))
            if mode_min >= p.hz_feed_check_min and inp.feed_temp is not None and \
                    inp.feed_temp - inp.heizzone < p.hz_feed_dt_min_k:
                return done(stop(f"Einspeisung nur {_fmt(inp.feed_temp - inp.heizzone)} K wärmer als Heizzone"))
            if allow_ww and ww_start:                          # WW hat Vorrang
                return done(run("WW", "Warmwasserzone zu kalt, Vorrang vor HZ"))
            if mode_min >= p.hz_min_run_min and inp.heizzone > hz_target + p.hz_band_k:
                return done(stop(f"Heizzone {_fmt(inp.heizzone)} °C erreicht (Ziel {_fmt(hz_target)} °C)"))
            return done(run("HZ", f"Heizzone halten, Ziel {_fmt(hz_target)} °C"))
        # Modus WW
        if mode_min >= p.ww_max_run_min:
            return done(stop(f"WW maximal {p.ww_max_run_min:.0f} min"))
        if missing_ww:
            return done(stop(f"Messwert fehlt: {missing_ww[0]}"))
        if mode_min >= p.ww_min_run_min:
            if inp.ww_zone >= p.ww_done:
                return done(stop(f"Warmwasser fertig ({_fmt(inp.ww_zone)} °C)"))
            if inp.heizzone > p.ww_heizzone_stop:
                return done(stop(f"Heizzone {_fmt(inp.heizzone)} °C > {_fmt(p.ww_heizzone_stop)} °C"))
            if not st.bhkw_ww_ok:
                return done(stop(f"BHKW oben {_fmt(inp.bhkw_top)} °C zu kalt"))
            if inp.pv_surplus:
                return done(stop("PV-Überschuss"))
        return done(run("WW", "Warmwasserzone laden"))

    # ---- steht: Startregeln
    if not common_ok:
        return done(Decision(False, None, blockers[0], None, ww_soll, hz_target))
    if st.pause_until and now < st.pause_until:
        return done(Decision(False, None, "erzwungene Pause", None, ww_soll, hz_target))
    pause = _min(st.stopped_at, now)
    if inp.pv_surplus:
        return done(Decision(False, None, "PV-Überschuss hat Vorrang", None, ww_soll, hz_target))

    ww_wait = False
    if not missing_ww and st.bhkw_ww_ok:
        if inp.ww_zone < p.ww_start_below or (inp.bhkw_running and inp.bhkw_full):
            ww_wait = pause < p.ww_min_pause_min
            if not ww_wait:
                why = ("Überlauf: BHKW-Speicher voll" if inp.ww_zone >= p.ww_start_below
                       else f"Warmwasserzone {_fmt(inp.ww_zone)} °C < {_fmt(p.ww_start_below)} °C")
                return done(run("WW", why))
    if allow_hz and not missing_hz and inp.heizzone < hz_target - p.hz_band_k:
        if not (b_ok or inp.wp_state in p.hz_states):
            return done(Decision(False, None, f"WP nicht im Heizbetrieb ({inp.wp_state})", None, ww_soll, hz_target))
        if not (inp.bhkw_running or st.reserve_ok):
            return done(Decision(False, None, f"BHKW-Reserve zu gering (Mitte oben {_fmt(inp.reserve_temp)} °C)",
                                 None, ww_soll, hz_target))
        if inp.wp_return >= ret_start:
            return done(Decision(False, None, f"WP-Rücklauf {_fmt(inp.wp_return)} °C zu warm zum Start",
                                 None, ww_soll, hz_target))
        if pause < p.hz_min_pause_min:
            return done(Decision(False, None, "Mindestpause", None, ww_soll, hz_target))
        return done(run("HZ", f"Heizzone {_fmt(inp.heizzone)} °C < {_fmt(hz_target - p.hz_band_k)} °C"))
    if missing_hz and allow_hz:
        return done(Decision(False, None, f"Messwert fehlt: {missing_hz[0]}", None, ww_soll, hz_target))
    if ww_wait:
        return done(Decision(False, None, "Mindestpause vor WW", None, ww_soll, hz_target))
    return done(Decision(False, None, "kein Bedarf", None, ww_soll, hz_target))
