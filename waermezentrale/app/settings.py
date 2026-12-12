"""Optionen (/data/options.json) → Einstellungen. Entity-Vorgaben = Spezifikation Abschnitt 2."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path

from .bhkw import BhkwParams
from .umschichtung import Params


@dataclass
class Entities:
    # Eingänge
    pump_switch: str = "switch.technikraum_grundfos_gateway_pumpe"
    pump_connected: str = "binary_sensor.technikraum_grundfos_gateway_verbunden"
    pump_flow: str = "sensor.technikraum_grundfos_gateway_forderstrom"
    pump_temp: str = "sensor.technikraum_grundfos_gateway_wassertemperatur"
    pump_mode_select: str = "select.technikraum_grundfos_gateway_regelart_einstellen"
    pump_flow_number: str = "number.technikraum_grundfos_gateway_sollwert_forderstrom"
    bhkw_top: str = "sensor.bhkw_br18_puffer_oben"
    reserve: str = "sensor.puffer_mitte_oben"
    bhkw_running: str = "binary_sensor.bhkw_motor_lauft"
    bhkw_full: str = "binary_sensor.bhkw_leistungsbegrenzung_rucklauf"
    ww_zone: str = "sensor.eu20l_boil1_actual_high_temperature"
    ww_climate: str = "climate.eu20l_boil1_hot_water"
    heizzone: str = "sensor.eu20l_buff1_actual_high_temperature"
    wp_return: str = "sensor.eu20l_hp1_return_line_temperature"
    wp_state: str = "sensor.eu20l_hp1_operating_state"
    wp_error: str = "sensor.eu20l_hp1_error_number"
    hc_targets: list[str] = field(default_factory=lambda: [
        "sensor.eu20l_hc1_target_temp_flow_line", "sensor.eu20l_hc2_target_temp_flow_line",
        "sensor.eu20l_hc3_target_temp_flow_line"])
    # PV-Überschuss (Ersatzlogik, solange PROPENS kein Signal liefert)
    pv_surplus: str = ""                 # optional binary_sensor; hat Vorrang vor der Ersatzlogik
    grid_power: str = "sensor.e3dc_farm_netzleistung"       # W, + = Bezug
    battery_power: str = "sensor.e3dc_farm_batterieleistung"  # W, + = Laden
    pv_power: str = "sensor.e3dc_farm_pv_leistung"           # W
    # Vorgaben von PROPENS
    freigabe: str = "input_select.umschichtung_freigabe"
    bhkw_start_planned: str = ""         # optional binary_sensor: Fahrplan-Start in ≤ 2 h
    kill_switch: str = ""                # optional input_boolean


@dataclass
class BhkwEntities:
    request: str = "input_boolean.propens_bhkw_anforderung"
    setpoint: str = "input_number.propens_bhkw_sollwert"
    heartbeat: str = "sensor.propens_hems_heartbeat"
    kill_switch: str = ""
    min_pause_h: str = "input_number.bhkw_mindestpause"
    automatik: str = "binary_sensor.bhkw_automatikbetrieb"
    bereit: str = "binary_sensor.bhkw_betriebsbereit"
    stoerung: str = "binary_sensor.bhkw_storung"
    neustartverzoegerung: str = "binary_sensor.bhkw_neustartverzogerung_aktiv"
    motor: str = "binary_sensor.bhkw_motor_lauft"
    speicher_voll: str = "binary_sensor.bhkw_leistungsbegrenzung_rucklauf"
    puffer_oben: str = "sensor.bhkw_br18_puffer_oben"


@dataclass
class BhkwSettings:
    betrieb: str = "schatten"            # aus | schatten | aktiv
    host: str = "192.168.1.115"
    port: int = 502
    unit: int = 10
    tick_s: int = 10                     # Entscheidung; der Handshake läuft im Aktivbetrieb im 1-s-Takt
    entities: BhkwEntities = field(default_factory=BhkwEntities)
    params: BhkwParams = field(default_factory=BhkwParams)


@dataclass
class Settings:
    betrieb: str = "schatten"            # schatten | aktiv
    freigabe_default: str = "WW + HZ"    # wenn die Freigabe-Entität fehlt
    write_ww_soll: bool = False          # §3 erst nach dem Versetzen des Lambda-Fühlers
    pv_surplus_kw: float = 1.5
    pv_window_min: float = 10
    tick_s: int = 30
    min_write_interval_s: int = 60
    entities: Entities = field(default_factory=Entities)
    params: Params = field(default_factory=Params)
    bhkw: BhkwSettings = field(default_factory=BhkwSettings)
    log_level: str = "info"
    data_dir: str = "/data"


def _merge(obj, data):
    names = {f.name for f in fields(obj)}
    for k, v in (data or {}).items():
        if k in names and v is not None:
            cur = getattr(obj, k)
            if isinstance(cur, tuple) and isinstance(v, list):
                v = tuple(v)
            setattr(obj, k, v)
    return obj


def load_settings(path: str | os.PathLike | None = None) -> Settings:
    path = Path(path or os.environ.get("OPTIONS_PATH", "/data/options.json"))
    raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    s = Settings()
    for k in ("betrieb", "freigabe_default", "write_ww_soll", "pv_surplus_kw", "pv_window_min",
              "tick_s", "min_write_interval_s", "log_level"):
        if raw.get(k) not in (None, ""):
            setattr(s, k, raw[k])
    _merge(s.entities, raw.get("entities"))
    _merge(s.params, raw.get("params"))
    b = raw.get("bhkw") or {}
    for k in ("betrieb", "host", "port", "unit", "tick_s"):
        if b.get(k) not in (None, ""):
            setattr(s.bhkw, k, b[k])
    _merge(s.bhkw.entities, b.get("entities"))
    _merge(s.bhkw.params, b.get("params"))
    if s.bhkw.betrieb not in ("aus", "schatten", "aktiv"):
        s.bhkw.betrieb = "schatten"
    s.data_dir = os.environ.get("DATA_DIR", str(path.parent))
    s.tick_s = int(max(10, min(120, s.tick_s)))
    if s.betrieb not in ("schatten", "aktiv"):
        s.betrieb = "schatten"
    return s
