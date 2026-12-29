"""Intraday correction of the PV forecast.

Same code in the Wärmeprognose add-on (``app/pv_intraday.py``) and in PROPENS HEMS
(``hems/operate/pv_intraday.py``), so both show and plan with the same corrected forecast.

From the hours of today that are over, the ratio measured / forecast is taken. Half of the
deviation (``alpha``) is carried to the remaining hours of today, and the factor is limited to
``1/cap … cap``. Until ``min_forecast_kwh`` of PV was expected today, the forecast stays as it is.

Backtest 22.–29.12.2026 (Hanschhof, Helios forecast, starts 10/11/12 h): error of the remaining
energy of the day −43 %, hourly error −23 %, worse in 3 of 27 cases.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

ALPHA = 0.5
CAP = 1.6
MIN_FORECAST_KWH = 0.8


@dataclass(frozen=True)
class Correction:
    factor: float
    forecast_kwh: float
    measured_kwh: float
    hours: int

    @property
    def active(self) -> bool:
        return self.factor != 1.0

    def as_dict(self) -> dict:
        return {
            "factor": round(self.factor, 3),
            "forecast_kwh": round(self.forecast_kwh, 2),
            "measured_kwh": round(self.measured_kwh, 2),
            "hours": self.hours,
        }


def _ok(x) -> bool:
    try:
        return x is not None and math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def correction(
    forecast_kwh: Iterable,
    measured_kwh: Iterable,
    *,
    alpha: float = ALPHA,
    cap: float = CAP,
    min_forecast_kwh: float = MIN_FORECAST_KWH,
) -> Correction:
    """Factor from the completed hours of today (pairs of forecast and measured kWh per hour;
    hours where one of them is missing are left out)."""
    sf = sa = 0.0
    n = 0
    for f, a in zip(forecast_kwh, measured_kwh):
        if _ok(f) and _ok(a):
            sf += max(0.0, float(f))
            sa += max(0.0, float(a))
            n += 1
    if sf < min_forecast_kwh or cap <= 1.0:
        return Correction(1.0, sf, sa, n)
    k = 1.0 + alpha * (sa / sf - 1.0)
    k = min(cap, max(1.0 / cap, k))
    return Correction(k, sf, sa, n)
