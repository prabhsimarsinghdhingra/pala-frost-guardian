"""Simulated forecast scenarios for the demo ("replay", "chaos" and live what-if).

These feed the REAL engine with synthetic ensembles so judges can watch each
behaviour on demand, and so the UI sliders can ask "what if it were clearer,
calmer or colder?". Every result built from here is labelled SIMULATED in
`Forecast.source`; never present these as live weather.

A night runs 18:00 -> 08:00 (15 hourly steps). `base` is the median MINIMUM AIR
temperature (around 06:00); evenings are warmer along a smooth curve.
"""
from __future__ import annotations

import math
import random

from .engine import Forecast, Hour

HOURS = 15                       # 18:00 .. 08:00 inclusive
TIMES = [f"{(18 + i) % 24:02d}:00" for i in range(HOURS)]

DEFAULTS = dict(base=1.0, cloud=5.0, wind=1.0, dewdep=6.0, age_h=1.0, trend=1.2, spread=1.0, outage=False)
LIMITS = dict(base=(-6.0, 14.0), cloud=(0.0, 100.0), wind=(0.0, 45.0), dewdep=(0.0, 14.0),
              age_h=(0.0, 24.0), trend=(-3.0, 5.0), spread=(0.1, 3.0))

SCENARIOS = {
    "clear_calm_cold": dict(label="Clear, calm, cold night", base=1.0, cloud=5, wind=1, dewdep=6, trend=1.2),
    "air_above_zero": dict(label="Air stays above 0 C, canopy still freezes", base=1.5, cloud=0, wind=0,
                           dewdep=8, spread=0.3, trend=1.5),
    "marginal": dict(label="Patchy cloud, light breeze (borderline)", base=1.2, cloud=40, wind=5,
                     dewdep=5, spread=1.2, trend=0.8),
    "cloudy_windy": dict(label="Cloudy and windy (safe)", base=6.0, cloud=90, wind=20, dewdep=4, trend=0.5),
    "aging_feed": dict(label="Weather feed 9 h old", base=1.0, cloud=5, wind=1, dewdep=6, age_h=9, trend=1.2),
    "stale_feed": dict(label="Weather feed 13 h old (chaos)", base=1.0, cloud=5, wind=1, dewdep=6, age_h=13),
    "feed_down": dict(label="Weather feed down (chaos)", outage=True),
}


def params_of(name: str) -> dict:
    if name not in SCENARIOS:
        raise KeyError(f"unknown scenario {name!r}")
    return clamp_params({k: v for k, v in SCENARIOS[name].items() if k != "label"})


def clamp_params(raw: dict) -> dict:
    """Fill defaults and clamp every knob into its allowed range (sliders are untrusted input)."""
    out = dict(DEFAULTS)
    for k, (lo, hi) in LIMITS.items():
        if k in raw and raw[k] not in (None, ""):
            try:
                v = float(raw[k])
            except (TypeError, ValueError):
                continue
            if math.isnan(v) or math.isinf(v):
                continue
            out[k] = min(hi, max(lo, v))
    o = raw.get("outage", False)
    out["outage"] = o in (True, 1, "1", "true", "True")
    return out


def _air_curve(i: int, base: float) -> float:
    """Median air temperature at step i: smooth cooling to a minimum near 06:00, then a little warming."""
    if i <= 12:
        return base + 5.0 * (1.0 - i / 12.0) ** 1.6
    return base + 1.2 * (i - 12)


def build_params(p: dict, now: float, night: int = 0, seed: int = 7, members: int = 30,
                 label: str = "what-if") -> Forecast:
    p = clamp_params(p)
    src = f"SIMULATED {label}"
    if p["outage"]:
        return Forecast([], 0.0, src, None)
    rnd = random.Random(seed + 101 * night)
    base = p["base"] + p["trend"] * night
    spread = p["spread"] * (1.0 + 0.25 * night)          # uncertainty grows with lead time
    ms = []
    for _ in range(members):
        shift = rnd.gauss(0, spread)
        cloud_off = rnd.gauss(0, 8)
        wind_off = rnd.gauss(0, 1.2)
        hrs = []
        for i in range(HOURS):
            temp = _air_curve(i, base) + shift + rnd.gauss(0, 0.12)
            wind_shape = 1.0 - 0.3 * math.sin(math.pi * i / 12.0)       # calmest in the small hours
            hrs.append(Hour(
                temp,
                temp - max(0.0, p["dewdep"] + rnd.gauss(0, 0.3)),
                min(100.0, max(0.0, p["cloud"] + cloud_off + rnd.gauss(0, 3))),
                max(0.0, p["wind"] * wind_shape + wind_off + rnd.gauss(0, 0.4)),
            ))
        ms.append(hrs)
    return Forecast(ms, fetched_at=now - p["age_h"] * 3600, source=src, times=list(TIMES))


def build(name: str, now: float, seed: int = 7, members: int = 30, hours: int = HOURS,
          night: int = 0) -> Forecast:
    """Named preset. (`hours` is kept for API compatibility; the night is always 15 hourly steps.)"""
    p = params_of(name)
    fc = build_params(p, now, night=night, seed=seed, members=members,
                      label=f"scenario: {SCENARIOS[name]['label']}")
    return fc
