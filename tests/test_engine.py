import random
import unittest

from pala.data import parse_ensemble
from pala.engine import Field, Forecast, Hour, assess
from pala.explain import check_numbers, scripted_explanation
from pala.planner import plan
from pala.thresholds import stage_for, threshold_for

NOW = 1_800_000_000.0


def night(base_temp, cloud, wind, dewdep=5.0, members=30, hours=12, spread=1.0, seed=1,
          age_h=1.0):
    rnd = random.Random(seed)
    ms = []
    for _ in range(members):
        shift = rnd.gauss(0, spread)
        ms.append([Hour(base_temp + shift - 0.3 * i / hours * 3, base_temp + shift - dewdep,
                        min(100, max(0, cloud + rnd.gauss(0, 5))), max(0, wind + rnd.gauss(0, 1)))
                   for i in range(hours)])
    return Forecast(ms, fetched_at=NOW - age_h * 3600, source="synthetic test data")


POTATO_VEG = Field("potato", "vegetative", threshold_for("potato", "vegetative"), "flat")


class EngineTests(unittest.TestCase):
    def test_cloudy_windy_night_is_green(self):
        a = assess(night(6.0, cloud=90, wind=20), POTATO_VEG, NOW)
        self.assertEqual(a.status, "ADVICE")
        self.assertEqual(a.level, "GREEN")

    def test_clear_calm_cold_night_is_red(self):
        a = assess(night(1.5, cloud=5, wind=1), POTATO_VEG, NOW)
        self.assertEqual(a.level, "RED")
        self.assertGreaterEqual(a.p_frost, 0.5)

    def test_air_above_zero_but_canopy_frost(self):
        """The Pala thesis: forecast air min is positive, canopy still hits threshold."""
        fc = night(2.0, cloud=0, wind=0, dewdep=8, spread=0.3)
        a = assess(fc, POTATO_VEG, NOW)
        self.assertTrue(min(h.temp_c for h in fc.members[0]) > 0)
        self.assertEqual(a.level, "RED")

    def test_low_lying_is_riskier_than_raised(self):
        fc = night(2.5, cloud=10, wind=2)
        low = assess(fc, Field("potato", "vegetative", -1.0, "low_lying"), NOW)
        high = assess(fc, Field("potato", "vegetative", -1.0, "raised"), NOW)
        self.assertGreater(low.p_frost, high.p_frost)

    def test_flowering_wheat_more_sensitive_than_tillering(self):
        fc = night(1.0, cloud=10, wind=2)
        flo = assess(fc, Field("wheat", "flowering", threshold_for("wheat", "flowering")), NOW)
        til = assess(fc, Field("wheat", "tillering", threshold_for("wheat", "tillering")), NOW)
        self.assertGreater(flo.p_frost, til.p_frost)

    def test_stale_data_refuses(self):
        a = assess(night(1.0, 5, 1, age_h=13), POTATO_VEG, NOW)
        self.assertEqual(a.status, "NO_ADVICE")
        self.assertIn("not advising", " ".join(a.reasons))

    def test_aging_data_reduces_confidence(self):
        a = assess(night(1.0, 5, 1, age_h=9), POTATO_VEG, NOW)
        self.assertEqual(a.status, "ADVICE")
        self.assertLess(a.confidence, 1.0)

    def test_too_few_members_refuses(self):
        a = assess(night(1.0, 5, 1, members=4), POTATO_VEG, NOW)
        self.assertEqual(a.status, "NO_ADVICE")

    def test_empty_forecast_refuses(self):
        a = assess(Forecast([], NOW, "none"), POTATO_VEG, NOW)
        self.assertEqual(a.status, "NO_ADVICE")

    def test_actions_lower_risk_and_are_sorted(self):
        rows = plan(night(1.5, cloud=20, wind=3), POTATO_VEG, NOW)
        self.assertEqual(len(rows), 3)
        for r in rows:
            self.assertLessEqual(r["p_after"], r["p_before"])
        self.assertEqual([r["p_after"] for r in rows], sorted(r["p_after"] for r in rows))

    def test_no_plan_when_no_advice(self):
        self.assertEqual(plan(night(1.0, 5, 1, age_h=20), POTATO_VEG, NOW), [])


class ExplainerTests(unittest.TestCase):
    def test_scripted_text_passes_its_own_checker(self):
        a = assess(night(1.5, 5, 1), POTATO_VEG, NOW)
        ok, bad = check_numbers(scripted_explanation(a), a)
        self.assertTrue(ok, bad)

    def test_checker_rejects_fabricated_number(self):
        a = assess(night(1.5, 5, 1), POTATO_VEG, NOW)
        ok, bad = check_numbers("Frost chance is 99% and canopy will hit -7.3 C.", a)
        self.assertFalse(ok)
        self.assertIn("99", bad)

    def test_no_advice_text_when_stale(self):
        a = assess(night(1.0, 5, 1, age_h=20), POTATO_VEG, NOW)
        self.assertTrue(scripted_explanation(a).startswith("No advice tonight"))


class NightWindowTests(unittest.TestCase):
    TIMES = [f"2026-12-{d:02d}T{h:02d}:00" for d in (17, 18) for h in range(24)]

    def test_evening_window(self):
        import datetime as dt
        from pala.data import night_indices
        idx = night_indices(self.TIMES, dt.datetime(2026, 12, 17, 14, 0))
        first, last = self.TIMES[idx[0]], self.TIMES[idx[-1]]
        self.assertEqual(first, "2026-12-17T18:00")
        self.assertEqual(last, "2026-12-18T08:00")

    def test_early_morning_uses_last_nights_window(self):
        import datetime as dt
        from pala.data import night_indices
        idx = night_indices(self.TIMES, dt.datetime(2026, 12, 18, 5, 0))
        self.assertEqual(self.TIMES[idx[0]], "2026-12-17T18:00")
        self.assertEqual(self.TIMES[idx[-1]], "2026-12-18T08:00")

    def test_parse_with_index_list(self):
        payload = {"hourly": {k: [1, 2, 3] for k in
                   ["temperature_2m", "dew_point_2m", "cloud_cover", "wind_speed_10m"]}}
        fc = parse_ensemble(payload, [0, 2], NOW, "t")
        self.assertEqual(len(fc.members[0]), 2)


class ScenarioTests(unittest.TestCase):
    def run_s(self, name):
        from pala.scenarios import build
        return assess(build(name, NOW), POTATO_VEG, NOW)

    def test_scenario_outcomes(self):
        self.assertEqual(self.run_s("clear_calm_cold").level, "RED")
        self.assertEqual(self.run_s("air_above_zero").level, "RED")
        self.assertEqual(self.run_s("cloudy_windy").level, "GREEN")

    def test_chaos_scenarios_refuse(self):
        self.assertEqual(self.run_s("stale_feed").status, "NO_ADVICE")
        self.assertEqual(self.run_s("feed_down").status, "NO_ADVICE")

    def test_aging_feed_lowers_confidence(self):
        a = self.run_s("aging_feed")
        self.assertEqual(a.status, "ADVICE")
        self.assertLess(a.confidence, 1.0)

    def test_every_scenario_is_labelled_simulated(self):
        from pala.scenarios import SCENARIOS, build
        for n in SCENARIOS:
            self.assertTrue(build(n, NOW).source.startswith("SIMULATED"))


class MiscTests(unittest.TestCase):
    def test_stage_lookup(self):
        self.assertEqual(stage_for("potato", 10), "emergence")
        self.assertEqual(stage_for("potato", 50), "tuber_bulking")

    def test_parse_ensemble_member_columns(self):
        payload = {"hourly": {
            "temperature_2m": [1, 2], "temperature_2m_member01": [1, 2],
            "dew_point_2m": [0, 1], "dew_point_2m_member01": [0, 1],
            "cloud_cover": [10, 10], "cloud_cover_member01": [10, 10],
            "wind_speed_10m": [3, 3], "wind_speed_10m_member01": [3, 3]}}
        fc = parse_ensemble(payload, slice(0, 2), NOW, "test")
        self.assertEqual(len(fc.members), 2)
        self.assertEqual(len(fc.members[0]), 2)


if __name__ == "__main__":
    unittest.main()
