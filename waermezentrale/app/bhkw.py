"""BHKW-Fahrplan umsetzen: welche Anforderung geht an die BR18 (Spezifikation Abschnitt 6).

Reine Logik. PROPENS plant, *wann* das BHKW laufen soll (input_boolean + Sollwert); diese Schicht
sorgt dafür, dass die BR18 nur sinnvolle und sichere Befehle bekommt:

- LOKAL  (Steuerwort Bit 0 = 0): BHKW arbeitet nach der Betriebsart am Panel (Puffer < 60 °C → Start).
          Rückfallstellung bei Störung, fehlendem Automatikbetrieb, PROPENS-Ausfall, Kill-Switch.
- AUS    (nur Bit 0): Fernsteuerung aktiv, keine Startanforderung.
- EIN    (Bit 0 + Bit 2, bei Sollwert < 100 % zusätzlich Bit 6 + 7 und Register 111).

Unter Fernsteuerung ist die Pufferlogik des Panels abgeschaltet. Deshalb liegt der Notstart
(oben < 55 °C bis ≥ 65 °C) hier. Fehler werden nie quittiert, der Automatikbetrieb wird nie per
Bus eingeschaltet (Bit 1 und Bit 9 bleiben immer 0).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

LOKAL, AUS, EIN = "lokal", "aus", "ein"


@dataclass
class BhkwParams:
    notstart_below: float = 55.0
    notstart_until: float = 65.0
    min_run_min: float = 120.0          # Spezifikation §6: Mindestlaufzeit 2 h
    min_pause_min: float = 120.0        # input_number.bhkw_mindestpause (2 h)
    heartbeat_max_s: float = 300.0
    setpoint_min: float = 50.0
    setpoint_max: float = 100.0


@dataclass
class BhkwInputs:
    request: bool | None = None         # PROPENS: BHKW soll laufen
    setpoint: float | None = None       # PROPENS: % (50–100)
    heartbeat_age_s: float | None = None
    kill: bool = False
    automatik: bool | None = None
    bereit: bool | None = None
    stoerung: bool | None = None
    neustartverzoegerung: bool = False
    motor: bool | None = None
    speicher_voll: bool = False         # Leistungsbegrenzung Rücklauf
    puffer_oben: float | None = None


@dataclass
class BhkwState:
    cmd: str = LOKAL
    motor_since: datetime | None = None
    motor_stop: datetime | None = None
    last_motor: bool | None = None
    notstart: bool = False


@dataclass
class BhkwDecision:
    cmd: str
    setpoint: float
    reason: str
    notstart: bool = False
    info: dict = field(default_factory=dict)


def _min(a: datetime | None, b: datetime) -> float:
    return (b - a).total_seconds() / 60 if a else 1e9


def _fmt(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def decide(inp: BhkwInputs, st: BhkwState, p: BhkwParams, now: datetime) -> BhkwDecision:
    # ---- Laufzeiten aus dem Motorzustand (läuft auch im Panelbetrieb mit)
    if inp.motor is not None and inp.motor != st.last_motor:
        if inp.motor:
            st.motor_since = now
        elif st.last_motor:
            st.motor_stop = now
        st.last_motor = inp.motor
    run_min = _min(st.motor_since, now) if inp.motor else 0.0
    pause_min = _min(st.motor_stop, now) if not inp.motor else 0.0

    sp = p.setpoint_max if inp.setpoint is None else min(max(inp.setpoint, p.setpoint_min), p.setpoint_max)
    info = {"laufzeit_min": round(run_min, 1) if inp.motor else None,
            "pause_min": round(pause_min, 1) if not inp.motor and st.motor_stop else None}

    def out(cmd: str, reason: str, setpoint: float = sp) -> BhkwDecision:
        st.cmd = cmd
        return BhkwDecision(cmd, setpoint if cmd == EIN else 0.0, reason, st.notstart, info)

    # ---- Rückfall auf Panelbetrieb
    if inp.kill:
        st.notstart = False
        return out(LOKAL, "Kill-Switch")
    if inp.stoerung is None or inp.automatik is None:
        st.notstart = False
        return out(LOKAL, "BHKW-Status unbekannt")
    if inp.stoerung:
        st.notstart = False
        return out(LOKAL, "BHKW-Störung (wird nicht quittiert)")
    if not inp.automatik:
        st.notstart = False
        return out(LOKAL, "BHKW nicht im Automatikbetrieb")
    if inp.heartbeat_age_s is None or inp.heartbeat_age_s > p.heartbeat_max_s:
        st.notstart = False
        return out(LOKAL, "PROPENS-Heartbeat fehlt")
    if inp.request is None:
        st.notstart = False
        return out(LOKAL, "keine Vorgabe von PROPENS")

    # ---- Notstart (ersetzt die 60-°C-Regel des Panels)
    if inp.puffer_oben is not None:
        if inp.puffer_oben < p.notstart_below:
            st.notstart = True
        elif inp.puffer_oben >= p.notstart_until:
            st.notstart = False
    elif st.notstart:
        st.notstart = False
        return out(LOKAL, "Puffer oben unbekannt")
    if st.notstart:
        return out(EIN, f"Notstart: Puffer oben {_fmt(inp.puffer_oben)} °C (bis {_fmt(p.notstart_until)} °C)",
                   p.setpoint_max)

    # ---- Fahrplan
    if inp.motor:
        if inp.speicher_voll:
            if run_min < p.min_run_min:
                return out(EIN, f"Speicher voll, aber Mindestlaufzeit ({run_min:.0f}/{p.min_run_min:.0f} min)")
            return out(AUS, "Speicher voll")
        if inp.request:
            return out(EIN, "Fahrplan")
        if run_min < p.min_run_min:
            return out(EIN, f"Fahrplan aus, Mindestlaufzeit ({run_min:.0f}/{p.min_run_min:.0f} min)")
        return out(AUS, "Fahrplanblock zu Ende")
    # Motor steht
    if not inp.request:
        return out(AUS, "kein Fahrplanblock")
    if inp.speicher_voll:
        return out(AUS, "Fahrplan, aber Speicher voll")
    if inp.neustartverzoegerung:
        return out(AUS, "Neustartverzögerung aktiv")
    if st.motor_stop and pause_min < p.min_pause_min:
        return out(AUS, f"Mindestpause ({pause_min:.0f}/{p.min_pause_min:.0f} min)")
    if st.cmd == EIN and not inp.bereit:
        return out(EIN, "Start angefordert")
    return out(EIN, "Fahrplan-Start")


# ---------------------------------------------------------------- BR18-Steuerwort
BIT_BUS, BIT_START, BIT_GLEIT, BIT_GLEIT_BUS = 0, 2, 6, 7


def control_word(cmd: str, setpoint: float) -> tuple[int, int]:
    """Steuerwort (Reg. 109) und externer Sollwert in % × 10 (Reg. 111)."""
    if cmd == LOKAL:
        return 0, 0
    if cmd == AUS:
        return 1 << BIT_BUS, 0
    w = (1 << BIT_BUS) | (1 << BIT_START)
    if setpoint < 100.0:                 # modulierend über Gleitwert vom Bus, sonst 100 %
        w |= (1 << BIT_GLEIT) | (1 << BIT_GLEIT_BUS)
        return w, int(round(setpoint * 10))
    return w, 0
