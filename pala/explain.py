"""Explanation layer.

scripted_explanation(): deterministic text built from the engine output.
This is the fallback used when Bedrock is unavailable (and is always safe).

check_numbers(): verifies that every number in any generated text (e.g. from
a Bedrock model) matches a value the engine actually produced. Use it to gate
LLM output: if it fails, show scripted_explanation() instead.
"""
from __future__ import annotations

import re

from .engine import Assessment


def scripted_explanation(a: Assessment) -> str:
    if a.status != "ADVICE":
        return "No advice tonight. " + " ".join(a.reasons) + \
               " Use your own judgement and local forecast."
    pct = round(a.p_frost * 100)
    text = (
        f"Frost risk tonight is {a.level}: about {pct}% chance that crop canopy "
        f"reaches {a.threshold_c:.1f} C or colder. Likely canopy minimum is "
        f"{a.canopy_min_p50:.1f} C (range {a.canopy_min_p10:.1f} to {a.canopy_min_p90:.1f} C). "
        f"Forecast data is {a.data_age_h:.1f} h old from {a.source}."
    )
    if a.reasons:
        text += " " + " ".join(a.reasons)
    return text


def allowed_numbers(a: Assessment) -> set[str]:
    from .engine import MIN_MEMBERS, STALE_AFTER_H
    vals = [f"{STALE_AFTER_H:.0f}", str(MIN_MEMBERS)]
    for label in [(a.window or {}).get(k) for k in ("start", "end", "coldest_time")]:
        if label:
            vals += re.findall(r"\d+(?:\.\d+)?", label)
    if a.p_frost is not None:
        vals += [f"{round(a.p_frost * 100)}"]
    for v in (a.canopy_min_p10, a.canopy_min_p50, a.canopy_min_p90, a.threshold_c, a.data_age_h):
        if v is not None:
            vals += [f"{v:.1f}", f"{abs(v):.1f}", f"{round(v)}", f"{abs(round(v))}"]
    vals += [str(a.n_members)]
    return set(vals)


def check_numbers(text: str, a: Assessment) -> tuple[bool, list[str]]:
    """Return (ok, offending_numbers). Any number not traceable to the engine fails."""
    found = re.findall(r"\d+(?:\.\d+)?", text)
    allowed = allowed_numbers(a)
    bad = [n for n in found if n not in allowed]
    return (not bad, bad)
