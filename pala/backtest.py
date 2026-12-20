"""Calibration harness on SYNTHETIC nights.

What this is: a workflow demonstration. A hidden "reference physics" (a cooling
constant the engine does not know) decides what really happened on each
synthetic night. We score the engine's probabilities against those outcomes
with the Brier score and a reliability table, then fit the engine's cooling
constant on a training split and re-score on a held-out test split.

What this is NOT: evidence of accuracy on real fields. Real calibration needs
real nights (e.g. the Open-Meteo historical archive) and observed outcomes.
Everything returned is labelled `synthetic: true`.
"""
from __future__ import annotations

import random

from .engine import COOLING_MAX_C, Field, Forecast, Hour, assess, member_canopy_min

REFERENCE_COOLING_C = 3.6         # hidden truth used only to generate outcomes
NOW = 1_800_000_000.0


def _night(rnd: random.Random, members: int = 30, hours: int = 14):
    base = rnd.uniform(-1.0, 6.0)
    cloud, wind, dewdep = rnd.uniform(0, 100), rnd.uniform(0, 18), rnd.uniform(1, 8)
    spread = rnd.uniform(0.4, 1.4)
    terrain = rnd.choice(["raised", "flat", "low_lying"])

    def member():
        shift = rnd.gauss(0, spread)
        return [Hour(base + shift - 0.3 * i / hours * 3, base + shift - dewdep,
                     min(100.0, max(0.0, cloud + rnd.gauss(0, 5))), max(0.0, wind + rnd.gauss(0, 1)))
                for i in range(hours)]

    ens = [member() for _ in range(members)]
    truth_member = member()                      # one more draw from the same weather distribution
    return ens, truth_member, terrain


def make_dataset(n: int = 300, seed: int = 11, threshold_c: float = -1.0):
    rnd = random.Random(seed)
    rows = []
    for _ in range(n):
        ens, truth, terrain = _night(rnd)
        outcome = member_canopy_min(truth, terrain, REFERENCE_COOLING_C) <= threshold_c
        rows.append((Forecast(ens, NOW - 3600, "synthetic"), Field("potato", "vegetative", threshold_c, terrain),
                     outcome))
    return rows


def _probs(rows, cooling):
    return [assess(fc, fld, NOW, cooling_max=cooling).p_frost for fc, fld, _ in rows]


def brier(ps, ys) -> float:
    return sum((p - float(y)) ** 2 for p, y in zip(ps, ys)) / len(ps)


def reliability(ps, ys, bins: int = 5):
    out = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, p in enumerate(ps) if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if idx:
            out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(idx),
                        "mean_predicted": round(sum(ps[i] for i in idx) / len(idx), 3),
                        "observed_rate": round(sum(1 for i in idx if ys[i]) / len(idx), 3)})
    return out


def stability(seeds: int = 8, n: int = 300) -> dict:
    """Repeat the whole fit-and-score procedure on independent synthetic datasets."""
    deltas, beats = [], 0
    for sd in range(1, seeds + 1):
        r = run(n=n, seed=sd)
        deltas.append(r["brier_test_before"] - r["brier_test_after"])
        beats += r["brier_test_after"] < r["brier_test_climatology"]
    m = sum(deltas) / len(deltas)
    sdv = (sum((d - m) ** 2 for d in deltas) / max(1, len(deltas) - 1)) ** 0.5
    return {"datasets": seeds, "nights_each": n, "beats_baseline": beats,
            "fit_better": sum(d > 0 for d in deltas), "fit_worse": sum(d < 0 for d in deltas),
            "mean_improvement": round(m, 4), "sd_improvement": round(sdv, 4)}


def run(n: int = 300, seed: int = 11, stability_seeds: int = 0) -> dict:
    rows = make_dataset(n, seed)
    cut = int(n * 0.6)
    train, test = rows[:cut], rows[cut:]
    ytr, yte = [r[2] for r in train], [r[2] for r in test]

    grid = [round(2.0 + 0.25 * i, 2) for i in range(11)]            # 2.0 .. 4.5
    train_scores = {c: brier(_probs(train, c), ytr) for c in grid}
    best = min(train_scores, key=train_scores.get)

    p_before, p_after = _probs(test, COOLING_MAX_C), _probs(test, best)
    out = {
        "synthetic": True,
        "reference_cooling_c": REFERENCE_COOLING_C,
        "note": "Synthetic nights with a hidden reference physics. Demonstrates the calibration workflow, "
                "not accuracy on real fields.",
        "n_nights": n, "n_train": len(train), "n_test": len(test),
        "frost_rate_test": round(sum(yte) / len(yte), 3),
        "default_cooling_c": COOLING_MAX_C, "fitted_cooling_c": best,
        "brier_test_before": round(brier(p_before, yte), 4),
        "brier_test_after": round(brier(p_after, yte), 4),
        "brier_test_climatology": round(brier([sum(yte) / len(yte)] * len(yte), yte), 4),
        "reliability_before": reliability(p_before, yte),
        "reliability_after": reliability(p_after, yte),
    }
    if stability_seeds:
        out["stability"] = stability(stability_seeds, n)
    return out
