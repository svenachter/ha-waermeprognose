from datetime import datetime, timedelta, timezone

from app.bhkw import AUS, EIN, LOKAL, BhkwInputs, BhkwParams, BhkwState, control_word, decide

T0 = datetime(2026, 12, 13, 6, 0, tzinfo=timezone.utc)
P = BhkwParams()


def ok(**kw):
    d = dict(request=False, setpoint=100, heartbeat_age_s=30, automatik=True, bereit=True,
             stoerung=False, motor=False, puffer_oben=70)
    d.update(kw)
    return BhkwInputs(**d)


def test_fallbacks_to_lokal():
    for kw, txt in ((dict(stoerung=True), "Störung"), (dict(automatik=False), "Automatik"),
                    (dict(heartbeat_age_s=400), "Heartbeat"), (dict(heartbeat_age_s=None), "Heartbeat"),
                    (dict(request=None), "Vorgabe"), (dict(kill=True), "Kill"),
                    (dict(stoerung=None), "unbekannt")):
        d = decide(ok(**kw), BhkwState(), P, T0)
        assert d.cmd == LOKAL and txt in d.reason, (kw, d.reason)


def test_schedule_start_and_min_run():
    st = BhkwState()
    assert decide(ok(request=True), st, P, T0).cmd == EIN
    decide(ok(request=True, motor=True), st, P, T0 + timedelta(minutes=2))
    d = decide(ok(request=False, motor=True), st, P, T0 + timedelta(minutes=60))
    assert d.cmd == EIN and "Mindestlaufzeit" in d.reason
    d = decide(ok(request=False, motor=True), st, P, T0 + timedelta(minutes=125))
    assert d.cmd == AUS
    # Mindestpause
    decide(ok(request=False, motor=False), st, P, T0 + timedelta(minutes=126))
    d = decide(ok(request=True), st, P, T0 + timedelta(minutes=180))
    assert d.cmd == AUS and "Mindestpause" in d.reason
    assert decide(ok(request=True), st, P, T0 + timedelta(minutes=250)).cmd == EIN


def test_full_storage_stops_after_min_run():
    st = BhkwState()
    decide(ok(request=True, motor=True), st, P, T0)
    assert decide(ok(request=True, motor=True, speicher_voll=True), st, P, T0 + timedelta(minutes=30)).cmd == EIN
    assert decide(ok(request=True, motor=True, speicher_voll=True), st, P, T0 + timedelta(minutes=121)).cmd == AUS
    assert decide(ok(request=True, speicher_voll=True), BhkwState(), P, T0).cmd == AUS


def test_notstart_hysteresis_and_setpoint():
    st = BhkwState()
    d = decide(ok(puffer_oben=54), st, P, T0)
    assert d.cmd == EIN and d.notstart and d.setpoint == 100
    assert decide(ok(puffer_oben=60, motor=True), st, P, T0 + timedelta(minutes=10)).cmd == EIN
    d = decide(ok(puffer_oben=65.5, motor=True), st, P, T0 + timedelta(minutes=200))
    assert d.cmd == AUS and not d.notstart
    # Notstart greift auch ohne Fahrplan, aber nicht bei Störung
    assert decide(ok(puffer_oben=50, stoerung=True), BhkwState(), P, T0).cmd == LOKAL


def test_setpoint_clamped():
    d = decide(ok(request=True, setpoint=30), BhkwState(), P, T0)
    assert d.setpoint == 50
    assert decide(ok(request=False), BhkwState(), P, T0).setpoint == 0


def test_control_words():
    assert control_word(LOKAL, 0) == (0, 0)
    assert control_word(AUS, 0) == (0b1, 0)
    assert control_word(EIN, 100) == (0b101, 0)
    assert control_word(EIN, 75) == (0b11000101, 750)     # Bus + Start + Gleitwert + Gleitwert über Bus
