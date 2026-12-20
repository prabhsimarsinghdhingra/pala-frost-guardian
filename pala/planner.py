"""Counterfactual action planner.

Each action has an assumed warming effect on canopy minimum temperature.
These effects are HEURISTIC placeholders; cite agronomy sources and label
them as estimates in the UI. Risk is recomputed by the same engine.
"""
from __future__ import annotations

from .engine import Assessment, Field, Forecast, assess, hourly_profile, risk_window

ACTIONS_C = {
    "light_irrigation_evening": 1.0,
    "smoke_or_straw_fires": 0.7,
    "cover_with_straw_or_cloth": 2.0,
}


def plan(fc: Forecast, fld: Field, now: float) -> list[dict]:
    base = assess(fc, fld, now, with_profile=False)
    if base.status != "ADVICE":
        return []
    rows = []
    for name, delta in ACTIONS_C.items():
        after = assess(fc, fld, now, delta_c=delta, with_profile=False)
        prof = hourly_profile(fc, fld, delta_c=delta)
        rows.append({
            "action": name,
            "assumed_warming_c": delta,
            "p_before": base.p_frost,
            "p_after": after.p_frost,
            "level_after": after.level,
            "canopy_p50_after": [r["canopy_p50"] for r in prof],   # overlay on the hourly chart
            "window_after": risk_window(prof),
        })
    rows.sort(key=lambda r: r["p_after"])
    return rows
