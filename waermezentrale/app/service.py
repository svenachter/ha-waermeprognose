"""Wärmezentrale: Umschichtung BHKW → WP-Speicher im 30-s-Takt (Schatten- oder Aktivbetrieb)."""
from __future__ import annotations

import asyncio
import json
import logging
import signal
import sqlite3
from collections import deque
from dataclasses import asdict, fields
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .bhkw import EIN, LOKAL, BhkwDecision, BhkwInputs, BhkwState, control_word, decide
from .br18 import Br18Link, ModbusTcp
from .ha import HomeAssistant
from .settings import Settings
from .umschichtung import MANUELL, Decision, Inputs, State, step

log = logging.getLogger(__name__)
UTC = timezone.utc
VERSION = "0.2.0"
KEEP_DAYS = 60


def num(x) -> float | None:
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def onoff(x) -> bool | None:
    s = str(x).lower() if x is not None else ""
    if s in ("on", "true", "1", "home"):
        return True
    if s in ("off", "false", "0"):
        return False
    return None


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS ticks (ts INTEGER PRIMARY KEY, pump INTEGER, mode TEXT,
                reason TEXT, actual INTEGER, data TEXT);
            CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);""")
        self.db.commit()

    def tick(self, now: datetime, d: Decision, actual: bool | None, data: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO ticks VALUES (?,?,?,?,?,?)",
                        (int(now.timestamp()), int(d.pump), d.mode, d.reason,
                         None if actual is None else int(actual), json.dumps(data, default=str)))
        self.db.execute("DELETE FROM ticks WHERE ts < ?",
                        (int((now - timedelta(days=KEEP_DAYS)).timestamp()),))
        self.db.commit()

    def agreement(self, since: datetime, tick_s: int = 30) -> dict:
        r = self.db.execute("SELECT COUNT(*), SUM(pump = actual), SUM(pump), SUM(actual) FROM ticks "
                            "WHERE ts >= ? AND actual IS NOT NULL", (int(since.timestamp()),)).fetchone()
        n = r[0] or 0
        return {"ticks": n, "uebereinstimmung": round((r[1] or 0) / n, 3) if n else None,
                "an_entscheidung_h": round((r[2] or 0) * tick_s / 3600, 1),
                "an_ist_h": round((r[3] or 0) * tick_s / 3600, 1)}

    def get(self, k, default=None):
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, k, v) -> None:
        self.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v, default=str)))
        self.db.commit()


def state_to_dict(st: State) -> dict:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in asdict(st).items()}


def state_from_dict(d: dict | None) -> State:
    st = State()
    for f in fields(State):
        v = (d or {}).get(f.name)
        if v is None:
            continue
        if f.name in ("mode_since", "on_since", "stopped_at", "pause_until"):
            v = datetime.fromisoformat(v)
        setattr(st, f.name, v)
    return st


class Service:
    def __init__(self, s: Settings):
        self.s = s
        self.store = Store(Path(s.data_dir) / "waermezentrale.sqlite")
        self.client = httpx.AsyncClient()
        self.ha = HomeAssistant(self.client)
        self.st = state_from_dict(self.store.get("state"))
        self.surplus = deque()                   # (ts, kW)
        self.last_write: dict[str, datetime] = {}
        self.last_reason = None
        self.ww_written: float | None = self.store.get("ww_written")
        self.stopping = False
        self.bst = self._load_bhkw_state()
        self.link: Br18Link | None = None
        self.last_bhkw_reason = None

    # ------------------------------------------------------------ inputs
    async def _st(self, eid: str):
        if not eid:
            return None
        try:
            s = await self.ha.state(eid)
        except Exception as ex:
            log.debug("%s nicht lesbar: %s", eid, ex)
            return None
        if not s or s.get("state") in ("unknown", "unavailable"):
            return None
        return s

    async def _v(self, eid: str):
        s = await self._st(eid)
        return s.get("state") if s else None

    async def pv_surplus(self, now: datetime) -> tuple[bool, float | None]:
        e = self.s.entities
        if e.pv_surplus:
            v = onoff(await self._v(e.pv_surplus))
            if v is not None:
                return v, None
        grid, bat, pv = num(await self._v(e.grid_power)), num(await self._v(e.battery_power)), \
            num(await self._v(e.pv_power))
        if grid is None or pv is None:
            return False, None
        # verfügbarer PV-Strom = Einspeisung + Batterieladung, höchstens die PV-Leistung
        kw = max(0.0, min(pv, max(0.0, -grid) + max(0.0, bat or 0.0)) / 1000)
        self.surplus.append((now, kw))
        while self.surplus and now - self.surplus[0][0] > timedelta(minutes=self.s.pv_window_min):
            self.surplus.popleft()
        mean = sum(v for _, v in self.surplus) / len(self.surplus)
        return mean >= self.s.pv_surplus_kw, round(mean, 2)

    async def read(self, now: datetime) -> tuple[Inputs, dict]:
        e = self.s.entities
        freigabe = await self._v(e.freigabe) or self.s.freigabe_default
        err = num(await self._v(e.wp_error))
        hc = [v for v in [num(await self._v(x)) for x in e.hc_targets] if v is not None]
        surplus, surplus_kw = await self.pv_surplus(now)
        inp = Inputs(
            freigabe=freigabe, kill=bool(onoff(await self._v(e.kill_switch))),
            pump_connected=onoff(await self._v(e.pump_connected)),
            pump_on=onoff(await self._v(e.pump_switch)),
            feed_temp=num(await self._v(e.pump_temp)),
            bhkw_top=num(await self._v(e.bhkw_top)), reserve_temp=num(await self._v(e.reserve)),
            bhkw_running=bool(onoff(await self._v(e.bhkw_running))),
            bhkw_full=bool(onoff(await self._v(e.bhkw_full))),
            bhkw_start_planned=bool(onoff(await self._v(e.bhkw_start_planned))),
            ww_zone=num(await self._v(e.ww_zone)), heizzone=num(await self._v(e.heizzone)),
            wp_return=num(await self._v(e.wp_return)), wp_state=await self._v(e.wp_state),
            wp_error=None if err is None else int(err), hc_targets=hc, pv_surplus=surplus)
        extra = {"pv_ueberschuss_kw": surplus_kw, "foerderstrom_ist": num(await self._v(e.pump_flow))}
        return inp, extra

    # ------------------------------------------------------------ outputs
    def _may_write(self, key: str, now: datetime) -> bool:
        t = self.last_write.get(key)
        return t is None or (now - t).total_seconds() >= self.s.min_write_interval_s

    async def actuate(self, d: Decision, inp: Inputs, now: datetime) -> list[str]:
        """Aktivbetrieb: Pumpe und (optional) WW-Soll schreiben. Gibt die Schreibvorgänge zurück."""
        e, p, done = self.s.entities, self.s.params, []
        if inp.freigabe == MANUELL:
            return done
        if d.pump != bool(inp.pump_on) and inp.pump_connected and self._may_write("pump", now):
            if d.pump:
                sel = await self._v(e.pump_mode_select)
                if sel != "Konstanter Förderstrom":
                    await self.ha.call_service("select.select_option", {
                        "entity_id": e.pump_mode_select, "option": "Konstanter Förderstrom"}, response=False)
                    done.append("Regelart")
                cur = num(await self._v(e.pump_flow_number))
                if cur is None or abs(cur - p.flow_m3h) > 0.05:
                    await self.ha.call_service("number.set_value", {
                        "entity_id": e.pump_flow_number, "value": p.flow_m3h}, response=False)
                    done.append(f"Förderstrom {p.flow_m3h}")
            await self.ha.call_service("switch.turn_on" if d.pump else "switch.turn_off",
                                       {"entity_id": e.pump_switch}, response=False)
            self.last_write["pump"] = now
            done.append("Pumpe " + ("Auto" if d.pump else "Stopp"))
        if self.s.write_ww_soll and d.ww_soll != self.ww_written and self._may_write("ww", now):
            await self.ha.call_service("climate.set_temperature", {
                "entity_id": e.ww_climate, "temperature": d.ww_soll}, response=False)
            self.ww_written = d.ww_soll
            self.store.put("ww_written", d.ww_soll)
            self.last_write["ww"] = now
            done.append(f"WW-Soll {d.ww_soll:g} °C")
        return done

    async def publish(self, d: Decision, inp: Inputs, extra: dict, now: datetime, writes: list[str]) -> None:
        agree = self.store.agreement(now - timedelta(hours=24), self.s.tick_s)
        attrs = {
            "friendly_name": "Wärmezentrale Umschichtung", "icon": "mdi:swap-vertical",
            "betrieb": self.s.betrieb, "version": VERSION, "pumpe_soll": d.pump, "pumpe_ist": inp.pump_on,
            "modus": d.mode, "grund": d.reason, "betriebspunkt": d.betriebspunkt,
            "hz_ziel": None if d.hz_target is None else round(d.hz_target, 1),
            "ww_soll": d.ww_soll, "ww_soll_schreiben": self.s.write_ww_soll,
            "freigabe": d.info.get("freigabe"), "sperren": d.info.get("blocker"),
            "bhkw_ww_ok": d.info.get("bhkw_ww_ok"), "reserve_ok": d.info.get("reserve_ok"),
            "reserve_grenze": d.info.get("reserve_off"), "ruecklauf_grenze": d.info.get("ret_stop"),
            "pv_ueberschuss": inp.pv_surplus, "laufzeit_min": d.info.get("laufzeit_min"),
            "pause_bis": self.st.pause_until.isoformat() if self.st.pause_until else None,
            "letzter_stopp": self.st.stopped_at.isoformat() if self.st.stopped_at else None,
            "schreibvorgaenge": writes, "vergleich_24h": agree, **extra,
        }
        await self.ha.set_state("sensor.waermezentrale_umschichtung", d.mode or "aus", attrs)
        await self.ha.set_state("sensor.waermezentrale_heartbeat", now.isoformat(timespec="seconds"), {
            "friendly_name": "Wärmezentrale Heartbeat", "device_class": "timestamp", "betrieb": self.s.betrieb})

    # ------------------------------------------------------------ loop
    def sync_external_stop(self, inp: Inputs, now: datetime) -> None:
        """Aktivbetrieb: Hat jemand (z. B. der HA-Sicherheitsstopp) die Pumpe gestoppt, übernehmen."""
        if self.s.betrieb != "aktiv" or self.st.mode is None or inp.pump_on is not False:
            return
        t = self.last_write.get("pump")
        if t and (now - t).total_seconds() < 90:
            return
        log.warning("Pumpe extern gestoppt, Modus %s beendet", self.st.mode)
        self.st.mode = self.st.mode_since = self.st.on_since = None
        self.st.stopped_at = now

    async def tick(self) -> None:
        now = datetime.now(UTC)
        inp, extra = await self.read(now)
        self.sync_external_stop(inp, now)
        d = step(inp, self.st, self.s.params, now)
        writes = []
        if self.s.betrieb == "aktiv":
            try:
                writes = await self.actuate(d, inp, now)
            except Exception as ex:
                log.warning("Schreiben fehlgeschlagen: %s", ex)
        self.store.put("state", state_to_dict(self.st))
        data = {"heizzone": inp.heizzone, "ww": inp.ww_zone, "ruecklauf": inp.wp_return,
                "bhkw_oben": inp.bhkw_top, "mitte_oben": inp.reserve_temp, "einspeisung": inp.feed_temp,
                "wp": inp.wp_state, "hz_ziel": d.hz_target, "bp": d.betriebspunkt, "pv": inp.pv_surplus}
        self.store.tick(now, d, inp.pump_on, data)
        await self.publish(d, inp, extra, now, writes)
        if d.changed or d.reason != self.last_reason:
            log.info("%s Pumpe %s · %s · %s%s", "[aktiv]" if self.s.betrieb == "aktiv" else "[schatten]",
                     "AN" if d.pump else "aus", d.mode or "-", d.reason,
                     (" · " + ", ".join(writes)) if writes else "")
            self.last_reason = d.reason

    # ------------------------------------------------------------ BHKW
    def _load_bhkw_state(self) -> BhkwState:
        d = self.store.get("bhkw_state") or {}
        st = BhkwState()
        for k in ("cmd", "last_motor", "notstart"):
            if k in d:
                setattr(st, k, d[k])
        for k in ("motor_since", "motor_stop"):
            if d.get(k):
                setattr(st, k, datetime.fromisoformat(d[k]))
        return st

    async def bhkw_inputs(self, now: datetime) -> tuple[BhkwInputs, dict]:
        e = self.s.bhkw.entities
        hb = await self._st(e.heartbeat)
        age = None
        if hb and hb.get("last_updated"):
            age = (now - datetime.fromisoformat(hb["last_updated"].replace("Z", "+00:00"))).total_seconds()
        req = await self._v(e.request)
        inp = BhkwInputs(
            request=onoff(req), setpoint=num(await self._v(e.setpoint)), heartbeat_age_s=age,
            kill=bool(onoff(await self._v(e.kill_switch))),
            automatik=onoff(await self._v(e.automatik)), bereit=onoff(await self._v(e.bereit)),
            stoerung=onoff(await self._v(e.stoerung)),
            neustartverzoegerung=bool(onoff(await self._v(e.neustartverzoegerung))),
            motor=onoff(await self._v(e.motor)), speicher_voll=bool(onoff(await self._v(e.speicher_voll))),
            puffer_oben=num(await self._v(e.puffer_oben)))
        src = "home_assistant"
        # Aktivbetrieb: frischere Werte direkt aus der BR18
        if self.link and self.link.st.connected and self.link.st.status:
            b = self.link.st.status
            inp.automatik, inp.bereit, inp.stoerung = b["automatik"], b["bereit"], b["stoerung"]
            inp.neustartverzoegerung, inp.motor = b["neustartverzoegerung"], b["motor"]
            inp.speicher_voll, inp.puffer_oben = b["leistungsbegrenzung_ruecklauf"], b["puffer_oben"]
            src = "br18"
        mp = num(await self._v(e.min_pause_h))
        if mp is not None:
            self.s.bhkw.params.min_pause_min = mp * 60
        return inp, {"quelle": src}

    async def bhkw_tick(self) -> None:
        now = datetime.now(UTC)
        inp, extra = await self.bhkw_inputs(now)
        aktiv = self.s.bhkw.betrieb == "aktiv"
        if aktiv and self.link and not self.link.st.connected:
            d = BhkwDecision(LOKAL, 0.0, "keine Verbindung zur BR18")
            decide(inp, self.bst, self.s.bhkw.params, now)        # Laufzeiten weiterführen
            self.bst.cmd = LOKAL
        else:
            d = decide(inp, self.bst, self.s.bhkw.params, now)
        if aktiv and self.link:
            self.link.set_command(d.cmd, d.setpoint)
        self.store.put("bhkw_state", state_to_dict(self.bst))
        word, sp = control_word(d.cmd, d.setpoint)
        link = self.link.st if self.link else None
        attrs = {
            "friendly_name": "Wärmezentrale BHKW", "icon": "mdi:engine", "betrieb": self.s.bhkw.betrieb,
            "version": VERSION, "befehl": d.cmd, "grund": d.reason, "sollwert_pct": d.setpoint or None,
            "notstart": d.notstart, "steuerwort": word, "sollwert_x10": sp,
            "anforderung_propens": inp.request, "sollwert_propens": inp.setpoint,
            "heartbeat_alter_s": None if inp.heartbeat_age_s is None else round(inp.heartbeat_age_s),
            "motor": inp.motor, "automatik": inp.automatik, "stoerung": inp.stoerung,
            "puffer_oben": inp.puffer_oben, "speicher_voll": inp.speicher_voll,
            "mindestpause_min": self.s.bhkw.params.min_pause_min, **d.info, **extra,
        }
        if link:
            attrs.update({"br18_verbunden": link.connected, "handshake": link.handshake,
                          "handshake_alter_s": link.handshake_age_s, "fehler": link.errors,
                          "letzter_fehler": link.last_error,
                          "bus_aktiv": link.status.get("bus_aktiv"),
                          "stoerung_95": link.status.get("stoerung_95"),
                          "anforderung_br18": link.status.get("anforderung")})
        await self.ha.set_state("sensor.waermezentrale_bhkw", d.cmd, attrs)
        if d.reason != self.last_bhkw_reason:
            log.info("[bhkw %s] %s · %s%s", self.s.bhkw.betrieb, d.cmd.upper(), d.reason,
                     f" · {d.setpoint:g} %" if d.cmd == EIN else "")
            self.last_bhkw_reason = d.reason

    async def bhkw_loop(self, stop: asyncio.Event) -> None:
        b = self.s.bhkw
        if b.betrieb == "aus":
            return
        if b.betrieb == "aktiv":
            self.link = Br18Link(ModbusTcp(b.host, b.port, b.unit))
            asyncio.create_task(self.link.run())
            log.warning("BHKW-Aktivbetrieb: Steuerwort + Handshake an %s:%s (Einheit %s)", b.host, b.port, b.unit)
        while not stop.is_set():
            try:
                await self.bhkw_tick()
            except Exception:
                log.exception("BHKW-Schritt fehlgeschlagen")
            try:
                await asyncio.wait_for(stop.wait(), timeout=b.tick_s)
            except asyncio.TimeoutError:
                pass
        if self.link:
            await self.link.stop()
            log.info("BHKW: beim Beenden auf LOKAL (Panelbetrieb) gestellt")

    async def shutdown(self) -> None:
        """Aktivbetrieb: beim Beenden Pumpe stoppen und WW-Soll auf 52 °C (Spezifikation §3/§8)."""
        if self.s.betrieb != "aktiv" or self.stopping:
            return
        self.stopping = True
        e = self.s.entities
        try:
            await self.ha.call_service("switch.turn_off", {"entity_id": e.pump_switch}, response=False)
            if self.s.write_ww_soll:
                await self.ha.call_service("climate.set_temperature", {
                    "entity_id": e.ww_climate, "temperature": self.s.params.ww_soll_normal}, response=False)
            log.info("Beendet: Pumpe gestoppt%s", ", WW-Soll 52 °C" if self.s.write_ww_soll else "")
        except Exception as ex:
            log.warning("Rückfallstellung nicht geschrieben: %s", ex)

    async def run(self) -> None:
        log.info("Wärmezentrale %s startet: Umschichtung %s (WW-Soll schreiben: %s), BHKW %s", VERSION,
                 self.s.betrieb.upper(), "ja" if self.s.write_ww_soll else "nein", self.s.bhkw.betrieb.upper())
        loop = asyncio.get_running_loop()
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:
                pass
        bhkw_task = asyncio.create_task(self.bhkw_loop(stop))
        while not stop.is_set():
            try:
                await self.tick()
            except Exception:
                log.exception("Regelschritt fehlgeschlagen")
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.s.tick_s)
            except asyncio.TimeoutError:
                pass
        await bhkw_task
        await self.shutdown()
