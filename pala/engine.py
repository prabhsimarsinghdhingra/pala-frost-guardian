"""Deterministic frost-risk engine.

The LLM never computes anything here. This module turns an ensemble forecast
into a probability that canopy temperature falls to the crop's damage
threshold, with explicit data-age and confidence handling.

Besides the single-number answer it also produces:
  * an hour-by-hour profile (air vs canopy, with the ensemble spread),
  * the risk window (when, during the night, the danger is),
  * the drivers (how much of the canopy-below-air gap comes from clear sky,
    calm wind, dry air and low-lying ground).

The radiative-cooling model is a HEURISTIC (see COOLING_MAX_C). Calibrate it
against replayed nights before trusting the numbers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median, quantiles

COOLING_MAX_C = 3.0          # max canopy-below-air offset on a perfect radiative night (heuristic)
CALM_WIND_KMH = 15.0         # wind at/above which radiative cooling is fully suppressed (heuristic)
DEWPOINT_DEP_FULL_C = 6.0    # dew-point depression at which dry-air effect saturates (heuristic)
LOW_LYING_EXTRA_C = {"raised": 0.0, "flat": 0.3, "low_lying": 1.0}

STALE_AFTER_H = 12.0         # refuse to advise beyond this data age
AGING_AFTER_H = 6.0          # confidence starts dropping here
MIN_MEMBERS = 10             # fewer ensemble members than this -> refuse

RISK_P = 0.5                 # hourly P(canopy <= threshold) at/above which an hour is "risk"
WATCH_P = 0.2                # ... "watch"


@dataclass
class Hour:
    temp_c: float
    dew_c: float
    cloud_pct: float
    wind_kmh: float


@dataclass
class Forecast:
    members: list[list[Hour]]   # members[m] = night-window hours for member m
    fetched_at: float           # epoch seconds when the data was fetched
    source: str = "unknown"
    times: list[str] | None = None   # "HH:MM" label per hour (same length as each member)


@dataclass
class Field:
    crop: str
    stage: str
    threshold_c: float
    terrain: str = "flat"       # raised | flat | low_lying


@dataclass
class Assessment:
    status: str                 # "ADVICE" or "NO_ADVICE"
    level: str = "UNKNOWN"      # GREEN | AMBER | RED | UNKNOWN
    p_frost: float | None = None
    canopy_min_p10: float | None = None
    canopy_min_p50: float | None = None
    canopy_min_p90: float | None = None
    threshold_c: float | None = None
    data_age_h: float | None = None
    confidence: float = 0.0
    n_members: int = 0
    source: str = "unknown"
    reasons: list[str] = field(default_factory=list)
    member_minima: list[float] = field(default_factory=list)
    reason_code: str | None = None          # missing | stale | thin (NO_ADVICE only)
    profile: list[dict] = field(default_factory=list)
    window: dict | None = None
    drivers: dict | None = None


# ---------------------------------------------------------------- physics

def _factors(h: Hour) -> tuple[float, float, float]:
    clear = max(0.0, 1.0 - h.cloud_pct / 100.0)
    calm = max(0.0, 1.0 - h.wind_kmh / CALM_WIND_KMH)
    dep = max(0.0, h.temp_c - h.dew_c)
    dry = min(1.0, dep / DEWPOINT_DEP_FULL_C)
    return clear, calm, dry


def _hour_offset(h: Hour, cooling_max: float = COOLING_MAX_C) -> float:
    clear, calm, dry = _factors(h)
    return cooling_max * clear * calm * (0.5 + 0.5 * dry)


def member_canopy_min(member: list[Hour], terrain: str, cooling_max: float = COOLING_MAX_C) -> float:
    extra = LOW_LYING_EXTRA_C[terrain]
    return min(h.temp_c - _hour_offset(h, cooling_max) - extra for h in member)


def _level(p: float) -> str:
    if p < 0.2:
        return "GREEN"
    if p < 0.5:
        return "AMBER"
    return "RED"


def _deciles(values: list[float]) -> list[float]:
    return quantiles(sorted(values), n=10, method="inclusive")


# ---------------------------------------------------------------- profile

def _label(fc: Forecast, i: int) -> str:
    if fc.times and i < len(fc.times):
        return fc.times[i]
    return f"+{i}h"


def hourly_profile(fc: Forecast, fld: Field, cooling_max: float = COOLING_MAX_C,
                   delta_c: float = 0.0) -> list[dict]:
    """Per-hour air and canopy temperatures across the ensemble.

    Empty if members are missing or have different lengths (then no chart).
    """
    if not fc.members:
        return []
    n = len(fc.members[0])
    if n == 0 or any(len(m) != n for m in fc.members):
        return []
    extra = LOW_LYING_EXTRA_C[fld.terrain]
    out = []
    for i in range(n):
        air = [m[i].temp_c for m in fc.members]
        can = [m[i].temp_c - _hour_offset(m[i], cooling_max) - extra + delta_c for m in fc.members]
        qc = _deciles(can)
        out.append({
            "t": _label(fc, i),
            "air_p50": round(median(air), 2),
            "canopy_p10": round(qc[0], 2),
            "canopy_p50": round(qc[4], 2),
            "canopy_p90": round(qc[8], 2),
            "p_below": round(sum(1 for x in can if x <= fld.threshold_c) / len(can), 3),
        })
    return out


def risk_window(profile: list[dict]) -> dict | None:
    """When is the danger? Contiguous span of risk (or watch) hours plus the coldest hour."""
    if not profile:
        return None
    coldest = min(range(len(profile)), key=lambda i: profile[i]["canopy_p50"])
    kind, idx = "none", []
    risk = [i for i, r in enumerate(profile) if r["p_below"] >= RISK_P]
    watch = [i for i, r in enumerate(profile) if r["p_below"] >= WATCH_P]
    if risk:
        kind, idx = "risk", risk
    elif watch:
        kind, idx = "watch", watch
    win = {
        "kind": kind,
        "coldest_index": coldest,
        "coldest_time": profile[coldest]["t"],
        "coldest_canopy_p50": profile[coldest]["canopy_p50"],
    }
    if idx:
        win.update(start_index=idx[0], end_index=idx[-1],
                   start=profile[idx[0]]["t"], end=profile[idx[-1]]["t"],
                   hours=idx[-1] - idx[0] + 1)
    return win


def drivers(fc: Forecast, fld: Field, hour_index: int, cooling_max: float = COOLING_MAX_C) -> dict | None:
    """Why is the canopy colder than the air at this hour? Medians across members."""
    if not fc.members or any(len(m) <= hour_index for m in fc.members):
        return None
    hs = [m[hour_index] for m in fc.members]
    cloud = median(h.cloud_pct for h in hs)
    wind = median(h.wind_kmh for h in hs)
    gap = median(max(0.0, h.temp_c - h.dew_c) for h in hs)
    air = median(h.temp_c for h in hs)
    cooling = median(_hour_offset(h, cooling_max) for h in hs)
    clear = median(_factors(h)[0] for h in hs)
    calm = median(_factors(h)[1] for h in hs)
    dry = median(_factors(h)[2] for h in hs)
    extra = LOW_LYING_EXTRA_C[fld.terrain]
    return {
        "time": _label(fc, hour_index),
        "air_c": round(air, 1),
        "cloud_pct": round(cloud),
        "wind_kmh": round(wind, 1),
        "dew_gap_c": round(gap, 1),
        "clear": round(clear, 2),     # 1.0 = no cloud
        "calm": round(calm, 2),       # 1.0 = no wind
        "dry": round(dry, 2),         # 1.0 = very dry air
        "cooling_c": round(cooling, 1),
        "terrain": fld.terrain,
        "terrain_extra_c": extra,
        "canopy_c": round(air - cooling - extra, 1),
    }


# ---------------------------------------------------------------- assess

def assess(fc: Forecast, fld: Field, now: float, delta_c: float = 0.0,
           cooling_max: float = COOLING_MAX_C, with_profile: bool = True) -> Assessment:
    """delta_c: warming from a protective action, applied to every member."""
    age_h = (now - fc.fetched_at) / 3600.0
    out = Assessment(status="NO_ADVICE", data_age_h=age_h if fc.members else None, threshold_c=fld.threshold_c,
                     n_members=len(fc.members), source=fc.source)

    if not fc.members or any(len(m) == 0 for m in fc.members):
        out.reasons.append("Forecast data is missing or empty.")
        out.reason_code = "missing"
        return out
    if age_h > STALE_AFTER_H:
        out.reasons.append(f"Forecast is {age_h:.1f} h old (limit {STALE_AFTER_H:.0f} h); not advising.")
        out.reason_code = "stale"
        return out
    if len(fc.members) < MIN_MEMBERS:
        out.reasons.append(f"Only {len(fc.members)} ensemble members (need {MIN_MEMBERS}); not advising.")
        out.reason_code = "thin"
        return out

    minima = sorted(member_canopy_min(m, fld.terrain, cooling_max) + delta_c for m in fc.members)
    p = sum(1 for x in minima if x <= fld.threshold_c) / len(minima)
    q = quantiles(minima, n=10, method="inclusive")   # deciles
    conf = 1.0
    if age_h > AGING_AFTER_H:
        conf -= 0.5 * (age_h - AGING_AFTER_H) / (STALE_AFTER_H - AGING_AFTER_H)
    conf = max(0.0, min(1.0, conf))

    out.status = "ADVICE"
    out.level = _level(p)
    out.p_frost = p
    out.canopy_min_p10, out.canopy_min_p50, out.canopy_min_p90 = q[0], q[4], q[8]
    out.confidence = conf
    out.member_minima = minima
    if conf < 1.0:
        out.reasons.append(f"Confidence reduced: data is {age_h:.1f} h old.")
    if with_profile:
        out.profile = hourly_profile(fc, fld, cooling_max, delta_c)
        out.window = risk_window(out.profile)
        if out.window is not None:
            out.drivers = drivers(fc, fld, out.window["coldest_index"], cooling_max)
    return out
