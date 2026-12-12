import asyncio
import json

import httpx

from app.service import Service
from app.settings import load_settings

STATES = {
    "switch.technikraum_grundfos_gateway_pumpe": "off",
    "binary_sensor.technikraum_grundfos_gateway_verbunden": "on",
    "sensor.technikraum_grundfos_gateway_forderstrom": "0.0",
    "sensor.technikraum_grundfos_gateway_wassertemperatur": "62",
    "select.technikraum_grundfos_gateway_regelart_einstellen": "Konstanter Förderstrom",
    "number.technikraum_grundfos_gateway_sollwert_forderstrom": "0.5",
    "sensor.bhkw_br18_puffer_oben": "70", "sensor.puffer_mitte_oben": "66",
    "binary_sensor.bhkw_motor_lauft": "off", "binary_sensor.bhkw_leistungsbegrenzung_rucklauf": "off",
    "sensor.eu20l_boil1_actual_high_temperature": "50", "sensor.eu20l_buff1_actual_high_temperature": "28.0",
    "sensor.eu20l_hp1_return_line_temperature": "29", "sensor.eu20l_hp1_operating_state": "CH",
    "sensor.eu20l_hp1_error_number": "0", "sensor.eu20l_hc1_target_temp_flow_line": "33.0",
    "sensor.e3dc_farm_netzleistung": "4000", "sensor.e3dc_farm_batterieleistung": "0",
    "sensor.e3dc_farm_pv_leistung": "0",
    "input_boolean.propens_bhkw_anforderung": "on", "input_number.propens_bhkw_sollwert": "100",
    "sensor.propens_hems_heartbeat": "x", "input_number.bhkw_mindestpause": "2.0",
    "binary_sensor.bhkw_automatikbetrieb": "on", "binary_sensor.bhkw_betriebsbereit": "on",
    "binary_sensor.bhkw_storung": "off", "binary_sensor.bhkw_neustartverzogerung_aktiv": "off",
}


def make(tmp_path, betrieb):
    (tmp_path / "options.json").write_text(json.dumps({"betrieb": betrieb, "entities": {
        "hc_targets": ["sensor.eu20l_hc1_target_temp_flow_line"]}}))
    s = load_settings(tmp_path / "options.json")
    posted, calls = {}, []

    def handler(req):
        path = req.url.path
        if req.method == "GET" and "/api/states/" in path:
            eid = path.rsplit("/", 1)[1]
            if eid not in STATES:
                return httpx.Response(404)
            from datetime import datetime, timezone
            return httpx.Response(200, json={"state": STATES[eid], "attributes": {},
                                             "last_updated": datetime.now(timezone.utc).isoformat()})
        if req.method == "POST" and "/api/states/" in path:
            posted[path.rsplit("/", 1)[1]] = json.loads(req.content)
            return httpx.Response(200, json={})
        if req.method == "POST" and "/api/services/" in path:
            calls.append((path.split("/api/services/")[1], json.loads(req.content)))
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    svc = Service(s)
    svc.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    svc.ha.client = svc.client
    return svc, posted, calls


def test_shadow_never_writes(tmp_path):
    svc, posted, calls = make(tmp_path, "schatten")
    asyncio.run(svc.tick())
    st = posted["sensor.waermezentrale_umschichtung"]
    assert st["state"] == "HZ" and st["attributes"]["pumpe_soll"] is True
    assert st["attributes"]["freigabe"] == "WW + HZ"          # Default, Freigabe-Entität fehlt
    assert calls == []
    assert "sensor.waermezentrale_heartbeat" in posted


def test_active_writes_flow_then_pump(tmp_path):
    svc, posted, calls = make(tmp_path, "aktiv")
    asyncio.run(svc.tick())
    names = [c[0] for c in calls]
    assert names == ["number/set_value", "switch/turn_on"]
    assert calls[0][1]["value"] == 0.3
    asyncio.run(svc.shutdown())
    assert calls[-1][0] == "switch/turn_off"


def test_state_survives_restart(tmp_path):
    svc, _, _ = make(tmp_path, "schatten")
    asyncio.run(svc.tick())
    svc2, _, _ = make(tmp_path, "schatten")
    assert svc2.st.mode == "HZ" and svc2.st.on_since is not None


def test_bhkw_shadow(tmp_path):
    svc, posted, calls = make(tmp_path, "schatten")
    asyncio.run(svc.bhkw_tick())
    b = posted["sensor.waermezentrale_bhkw"]
    assert b["state"] == "ein" and b["attributes"]["grund"] == "Fahrplan-Start"
    assert b["attributes"]["steuerwort"] == 5 and calls == []
    STATES["binary_sensor.bhkw_storung"] = "on"
    try:
        asyncio.run(svc.bhkw_tick())
        assert posted["sensor.waermezentrale_bhkw"]["state"] == "lokal"
    finally:
        STATES["binary_sensor.bhkw_storung"] = "off"


def test_bhkw_active_with_fake_br18(tmp_path):
    from tests.test_br18 import FakeBr18

    async def go():
        fake = FakeBr18()
        fake.regs[16] = 0b1001          # Automatik, bereit, Motor steht
        srv = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
        svc, posted, calls = make(tmp_path, "schatten")
        svc.s.bhkw.betrieb, svc.s.bhkw.host = "aktiv", "127.0.0.1"
        svc.s.bhkw.port, svc.s.bhkw.tick_s = srv.sockets[0].getsockname()[1], 0.2
        stop = asyncio.Event()
        task = asyncio.create_task(svc.bhkw_loop(stop))
        await asyncio.sleep(1.6)
        stop.set()
        await task
        srv.close()
        await srv.wait_closed()
        words = [w[1][0] for w in fake.writes]
        return words, posted["sensor.waermezentrale_bhkw"]["attributes"]

    words, attrs = asyncio.run(go())
    assert 5 in words, words                      # EIN (Bus + Start) wurde gesendet
    assert words[-1] == 0                         # beim Beenden LOKAL
    assert attrs["quelle"] == "br18" and attrs["br18_verbunden"]
