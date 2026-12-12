from datetime import datetime, timedelta, timezone

from app.umschichtung import Inputs, Params, State, step

T0 = datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc)
P = Params()


def base(**kw):
    d = dict(freigabe="WW + HZ", pump_connected=True, pump_on=False, feed_temp=60, bhkw_top=70,
             reserve_temp=65, ww_zone=50, heizzone=29.5, wp_return=29, wp_state="CH", wp_error=0,
             hc_targets=[32.7, 30.8, 33.0])
    d.update(kw)
    return Inputs(**d)


def run_for(st, inp, minutes, start=T0, step_s=30):
    d = None
    t = start
    for _ in range(int(minutes * 60 / step_s)):
        d = step(inp, st, P, t)
        t += timedelta(seconds=step_s)
    return d, t


def test_hz_target_and_start():
    st = State()
    d = step(base(heizzone=28.9), st, P, T0)          # Ziel 30,0 → EIN < 29,0
    assert d.pump and d.mode == "HZ" and d.betriebspunkt == "A" and abs(d.hz_target - 30.0) < 1e-9
    st2 = State()
    assert not step(base(heizzone=29.5), st2, P, T0).pump


def test_hz_min_run_then_stop_at_target():
    st = State()
    step(base(heizzone=28.5), st, P, T0)
    d = step(base(heizzone=31.5), st, P, T0 + timedelta(minutes=5))
    assert d.pump, "Mindestlaufzeit 10 min"
    d = step(base(heizzone=31.5), st, P, T0 + timedelta(minutes=11))
    assert not d.pump and "erreicht" in d.reason
    # Mindestpause 5 min
    assert not step(base(heizzone=28.0), st, P, T0 + timedelta(minutes=13)).pump
    assert step(base(heizzone=28.0), st, P, T0 + timedelta(minutes=17)).pump


def test_hz_immediate_stops():
    for kw, txt in ((dict(wp_return=32.5), "Rücklauf"), (dict(reserve_temp=54.0), "Reserve"),
                    (dict(pv_surplus=True), "PV"), (dict(wp_state="DHW"), "Warmwasser"),
                    (dict(wp_error=31), "Fehler"), (dict(pump_connected=False), "verbunden")):
        st = State()
        step(base(heizzone=28.5), st, P, T0)
        d = step(base(heizzone=28.5, **kw), st, P, T0 + timedelta(minutes=1))
        assert not d.pump and txt in d.reason, (kw, d.reason)


def test_hz_feed_check_after_6_min():
    st = State()
    step(base(heizzone=28.5, feed_temp=35), st, P, T0)
    assert step(base(heizzone=28.5, feed_temp=35), st, P, T0 + timedelta(minutes=5)).pump
    d = step(base(heizzone=28.5, feed_temp=35), st, P, T0 + timedelta(minutes=7))
    assert not d.pump and "Einspeisung" in d.reason


def test_reserve_hysteresis_and_planned_start():
    st = State()
    assert not step(base(heizzone=28, reserve_temp=56), st, P, T0).pump      # nie über 58 gewesen
    assert step(base(heizzone=28, reserve_temp=56, bhkw_start_planned=True), State(), P, T0).pump
    assert step(base(heizzone=28, reserve_temp=40, bhkw_running=True), State(), P, T0).pump


def test_ww_start_priority_and_stops():
    st = State()
    d = step(base(ww_zone=40, heizzone=28), st, P, T0)
    assert d.mode == "WW"
    d = step(base(ww_zone=58.5, heizzone=28), st, P, T0 + timedelta(minutes=5))
    assert d.pump, "Mindestlaufzeit"
    d = step(base(ww_zone=58.5, heizzone=28), st, P, T0 + timedelta(minutes=10))
    assert not d.pump and "fertig" in d.reason
    st = State()
    step(base(ww_zone=40), st, P, T0)
    d, _ = run_for(st, base(ww_zone=45), 45.5)
    assert not d.pump and "maximal" in d.reason
    assert step(base(ww_zone=45), st, P, T0 + timedelta(minutes=50)).reason == "Mindestpause vor WW"


def test_ww_needs_hot_bhkw_and_overflow_start():
    assert not step(base(ww_zone=40, bhkw_top=55, heizzone=29.5), State(), P, T0).pump
    d = step(base(ww_zone=50, bhkw_running=True, bhkw_full=True, heizzone=29.5), State(), P, T0)
    assert d.pump and "Überlauf" in d.reason


def test_ww_preempts_hz():
    st = State()
    step(base(heizzone=28.5), st, P, T0)
    d = step(base(heizzone=28.5, ww_zone=44), st, P, T0 + timedelta(minutes=2))
    assert d.mode == "WW" and d.pump


def test_betriebspunkt_b():
    inp = base(freigabe="WW + HZ + Verdrängung", bhkw_running=True, heizzone=31.5, wp_state="TIME-BLOCK")
    d = step(inp, State(), P, T0)                    # Ziel 33,0 → EIN < 32,0
    assert d.pump and d.betriebspunkt == "B" and d.info["ret_stop"] == 35.0
    assert not step(base(freigabe="WW + HZ + Verdrängung", heizzone=31.5), State(), P, T0).pump


def test_continuous_limit_forces_pause():
    st = State()
    cold = base(heizzone=20, wp_return=25, feed_temp=60)
    d, t = run_for(st, cold, 110.5)
    assert not d.pump and "Dauerlauf" in d.reason
    assert not step(cold, st, P, t + timedelta(minutes=2)).pump
    assert step(cold, st, P, t + timedelta(minutes=6)).pump


def test_freigabe_and_kill_and_ww_soll():
    assert not step(base(freigabe="Aus", heizzone=25), State(), P, T0).pump
    assert not step(base(kill=True, heizzone=25), State(), P, T0).pump
    assert step(base(freigabe="Nur WW", heizzone=25), State(), P, T0).pump is False
    assert step(base(), State(), P, T0).ww_soll == 45
    assert step(base(bhkw_top=50), State(), P, T0).ww_soll == 52
    assert step(base(freigabe="Aus"), State(), P, T0).ww_soll == 52
    assert step(base(pump_connected=False), State(), P, T0).ww_soll == 52


def test_missing_values_never_start():
    assert not step(base(heizzone=None, ww_zone=None), State(), P, T0).pump
    assert not step(base(hc_targets=[]), State(), P, T0).pump
