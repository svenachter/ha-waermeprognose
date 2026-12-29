import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from app import pv_intraday
from tests.test_service_api import svc  # noqa: F401  (fixture)

TZ = ZoneInfo("Europe/Berlin")


def test_factor_half_the_deviation_and_capped():
    c = pv_intraday.correction([1.0, 2.0, 1.0], [2.0, 4.0, 2.0])      # measured = 2 × forecast
    assert c.factor == pytest.approx(1.5) and c.hours == 3 and c.active
    c = pv_intraday.correction([1.0, 1.0], [5.0, 5.0])                # 5 × -> capped
    assert c.factor == pytest.approx(1.6)
    c = pv_intraday.correction([2.0, 2.0], [0.0, 0.2])                # nearly nothing -> lower cap
    assert c.factor == pytest.approx(1 / 1.6)


def test_no_correction_before_enough_forecast_and_with_gaps():
    assert pv_intraday.correction([0.3, 0.4], [1.0, 1.0]).factor == 1.0   # 0.7 kWh < 0.8
    c = pv_intraday.correction([1.0, None, 1.0, float("nan")], [1.5, 9.0, 1.5, 9.0])
    assert c.hours == 2 and c.factor == pytest.approx(1.25)
    assert pv_intraday.correction([], []).factor == 1.0


def test_matches_backtest_case_29_12():
    # Tue 29.12.2026 until 11:00: forecast 0.26+1.46+3.47 kWh, measured 1.01+4.27+7.26 kWh
    c = pv_intraday.correction([0.26, 1.46, 3.47], [1.01, 4.27, 7.26])
    assert c.factor == pytest.approx(1.6)


def test_service_corrects_only_today_and_keeps_raw(svc):  # noqa: F811
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    midnight = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    past = []
    h = midnight
    while h < now:
        past.append(h)
        h += timedelta(hours=1)
    if len(past) < 1:
        pytest.skip("just after midnight")
    # stored raw forecast: 1 kWh per past hour, issued 2 h ahead; measured: 2 kW mean
    for t in past:
        svc.store.save_forecast(t - timedelta(hours=2), [(t, 0, 0, 0, 1.0, 0, 1.0)])
    orig = svc.ha.statistics

    async def stats(ids, start, end, period="hour", types=("change",)):
        out = await orig(ids, start, end, period, types)
        if "sensor.e3dc_farm_pv_leistung" in out:
            for r in out["sensor.e3dc_farm_pv_leistung"]:
                r["mean"] = 2000.0
        return out
    svc.ha.statistics = stats

    async def go():
        await svc.startup()
        return await svc.run_once()
    res = asyncio.run(go())
    k = res["pv"]["intraday"]["factor"]
    assert k == pytest.approx(1.5) if len(past) >= 1 else k == 1.0
    today = datetime.now(TZ).date()
    raw = svc._pv_raw
    for r, x in zip(res["series"], raw):
        t = datetime.fromisoformat(r["t"])
        if np.isfinite(x) and x > 0:
            want = x * k if t.astimezone(TZ).date() == today else x
            assert r["pv_kw"] == pytest.approx(want, abs=2e-3)
    attr = svc.ha.published["sensor.waermeprognose_zeitreihe"][1]["pv_intraday"]
    assert attr["factor"] == pytest.approx(1.5)
    # stored pv_raw stays uncorrected, so the factor does not feed on itself
    later = svc.store.pv_raw_for(now, now + timedelta(days=2), min_lead_s=0)
    tomorrow_pv = [v for v in later.values() if v]
    assert tomorrow_pv and max(tomorrow_pv) <= 2.0 + 1e-6      # fake Helios: 2 kW -> ≤ 2 kWh/h


def test_intraday_off(svc):  # noqa: F811
    svc.s.pv.intraday = False

    async def go():
        await svc.startup()
        return await svc.run_once()
    res = asyncio.run(go())
    assert "intraday" not in res["pv"]
    assert svc.ha.published["sensor.waermeprognose_zeitreihe"][1]["pv_intraday"] is None
