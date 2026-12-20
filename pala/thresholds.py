"""Crop frost-damage thresholds by growth stage.

!! PLACEHOLDER VALUES !!  These are rough, illustrative numbers so the engine
can run. Before submitting, replace them with values from ICAR / Punjab
Agricultural University / published agronomy sources and cite them in the
README. Keep this file as the single place thresholds live.

Threshold = canopy temperature (deg C) at or below which damage is assumed.
"""

THRESHOLDS_C = {
    "potato": {
        "emergence": -0.5,
        "vegetative": -1.0,
        "tuber_bulking": -1.5,
        "maturity": -2.0,
    },
    "wheat": {
        "tillering": -4.0,
        "jointing": -2.0,
        "flowering": -1.0,
        "grain_fill": -2.0,
    },
}

# Sowing-date -> stage lookup (days after sowing). Illustrative, per crop.
STAGE_BY_DAS = {
    "potato": [(0, 20, "emergence"), (20, 45, "vegetative"),
               (45, 80, "tuber_bulking"), (80, 999, "maturity")],
    "wheat": [(0, 45, "tillering"), (45, 90, "jointing"),
              (90, 110, "flowering"), (110, 999, "grain_fill")],
}


def stage_for(crop: str, days_after_sowing: int) -> str:
    for lo, hi, stage in STAGE_BY_DAS[crop]:
        if lo <= days_after_sowing < hi:
            return stage
    raise ValueError(f"no stage for {crop} at {days_after_sowing} DAS")


def threshold_for(crop: str, stage: str) -> float:
    return THRESHOLDS_C[crop][stage]
