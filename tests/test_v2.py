"""Tests for the hourly profile, risk window, drivers, simulator knobs, localized text,
history/outcomes and the persistence rules."""
import datetime as dt
import unittest

from pala import handlers, i18n
from pala.engine import Field, Forecast, Hour, assess
from pala.explain import check_numbers
from pala.scenarios import LIMITS, SCENARIOS, build, build_params, clamp_params, params_of
from tests.test_engine import NOW, POTATO_VEG
from tests.test_local import BackendCase, ev


def a_for(**kw):
    p = {**params_of("clear_calm_cold"), **kw}
    return assess(build_params(p, NOW), POTATO_VEG, NOW)


class ProfileTests(unittest.TestCase):
    def test_profile_window_and_drivers_on_a_cold_clear_night(self):
        a = a_for()
        self.assertEqual(a.status, "ADVICE")
        self.assertEqual(len(a.profile), 15)
        self.assertEqual(a.profile[0]["t"], "18:00")
        self.assertEqual(a.profile[-1]["t"], "08:00")
        self.assertEqual(a.window["kind"], "risk")
        self.assertLessEqual(a.window["start_index"], a.window["end_index"])
        self.assertTrue(all(r["canopy_p10"] <= r["canopy_p50"] <= r["canopy_p90"] for r in a.profile))
        # leaf level is colder than air at the coldest hour, by exactly the reported cooling + terrain extra
        d = a.drivers
        self.assertLess(d["canopy_c"], d["air_c"])
        self.assertAlmostEqual(d["air_c"] - d["cooling_c"] - d["terrain_extra_c"], d["canopy_c"], delta=0.15)

    def test_overall_risk_is_at_least_the_worst_hour(self):
        a = a_for()
        self.assertGreaterEqual(a.p_frost + 1e-9, max(r["p_below"] for r in a.profile))

    def test_more_cloud_or_wind_never_raises_risk(self):
        for knob, values in (("cloud", (5, 40, 80)), ("wind", (1, 8, 20))):
            ps = [a_for(**{knob: v}).p_frost for v in values]
            self.assertEqual(ps, sorted(ps, reverse=True), (knob, ps))

    def test_actions_never_raise_risk_and_carry_overlay(self):
        from pala.planner import plan
        fc = build("clear_calm_cold", NOW)
        rows = plan(fc, POTATO_VEG, NOW)
        self.assertEqual(len(rows), 3)
        for r in rows:
            self.assertLessEqual(r["p_after"], r["p_before"])
            self.assertEqual(len(r["canopy_p50_after"]), 15)

    def test_refusal_codes(self):
        self.assertEqual(a_for(age_h=13).reason_code, "stale")
        empty = assess(Forecast([], 0.0, "x"), POTATO_VEG, NOW)
        self.assertEqual((empty.reason_code, empty.data_age_h), ("missing", None))
        few = Forecast(build("clear_calm_cold", NOW).members[:5], NOW, "x")
        self.assertEqual(assess(few, POTATO_VEG, NOW).reason_code, "thin")

    def test_no_chart_when_member_lengths_differ(self):
        fc = build("clear_calm_cold", NOW)
        fc.members[0] = fc.members[0][:10]
        self.assertEqual(assess(fc, POTATO_VEG, NOW).profile, [])


class SimulatorTests(unittest.TestCase):
    def test_clamp_and_garbage(self):
        p = clamp_params({"base": "999", "cloud": -5, "wind": "abc", "spread": "nan", "age_h": 1e9, "outage": "1"})
        self.assertEqual(p["base"], LIMITS["base"][1])
        self.assertEqual(p["cloud"], 0.0)
        self.assertEqual(p["spread"], 1.0)                 # nan ignored -> default
        self.assertEqual(p["age_h"], LIMITS["age_h"][1])
        self.assertTrue(p["outage"])
        self.assertFalse(clamp_params({})["outage"])

    def test_air_above_zero_preset_really_keeps_air_above_zero(self):
        fc = build("air_above_zero", NOW)
        self.assertGreater(min(h.temp_c for m in fc.members for h in m), 0.0)
        self.assertEqual(assess(fc, POTATO_VEG, NOW).level, "RED")

    def test_nights_warm_with_trend_and_all_labelled_simulated(self):
        a0 = assess(build("clear_calm_cold", NOW, night=0), POTATO_VEG, NOW)
        a3 = assess(build("clear_calm_cold", NOW, night=3), POTATO_VEG, NOW)
        self.assertGreater(a0.p_frost, a3.p_frost)
        for n in SCENARIOS:
            self.assertTrue(build(n, NOW, night=2).source.startswith("SIMULATED"))


class LocalizedTextTests(unittest.TestCase):
    def test_every_localized_sentence_passes_the_number_checker(self):
        n = 0
        for terr in ("raised", "flat", "low_lying"):
            fld = Field("potato", "vegetative", -1.0, terr)
            for name in SCENARIOS:
                for night in range(4):
                    a = assess(build(name, NOW, night=night), fld, NOW)
                    for lang in i18n.LANGS:
                        for text in (i18n.headline(a, lang), i18n.explanation(a, lang)):
                            ok, bad = check_numbers(text, a)
                            self.assertTrue(ok, (name, night, lang, bad, text))
                            n += 1
        self.assertGreater(n, 400)

    def test_unknown_language_falls_back_to_english(self):
        a = a_for()
        self.assertEqual(i18n.headline(a, "xx"), i18n.headline(a, "en"))


class HistoryAndOutcomeTests(BackendCase):
    P = {"field_id": "f1"}

    def assess(self, user="farmer", **qs):
        return handlers.assess_api_handler(ev(qs={"as": user, **qs}, path=self.P), None)

    def night_today(self):
        return handlers.current_night_date(dt.datetime.now(handlers.IST).replace(tzinfo=None)).isoformat()

    def test_slider_previews_are_not_saved_but_demo_alerts_are_labelled(self):
        self.assess(sim="1", base="1", cloud="5", wind="1", dewdep="6")
        self.assertEqual(len(self.b.table("ASSESSMENTS_TABLE").rows), 0)
        self.assess(sim="1", base="1", cloud="5", wind="1", dewdep="6", alert="1")
        rows = list(self.b.table("ASSESSMENTS_TABLE").rows.values())
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["simulated"])

    def test_response_has_four_nights_and_all_languages(self):
        import json
        r = json.loads(self.assess(scenario="clear_calm_cold")["body"])
        self.assertEqual(len(r["nights"]), 4)
        self.assertEqual(set(r["nights"][0]["headline"]), {"en", "hi", "pa"})
        self.assertEqual(r["explanation"], r["explanations"]["en"])
        self.assertTrue(r["simulated"])

    def test_history_consent(self):
        self.assertEqual(handlers.history_handler(ev(qs={"as": "stranger"}, path=self.P), None)["statusCode"], 403)
        self.assertEqual(handlers.history_handler(ev(qs={}, path=self.P), None)["statusCode"], 400)
        self.assertEqual(handlers.history_handler(ev(qs={"as": "farmer"}, path=self.P), None)["statusCode"], 200)

    def _live_row(self, level="RED"):
        self.b.table("ASSESSMENTS_TABLE").put_item(Item={
            "field_id": "f1", "ts": "2026-01-01T00:00:00+00:00", "night": self.night_today(), "simulated": False,
            "status": "ADVICE", "level": level, "p_frost": 0.8, "canopy_min_p50": -2.0})

    def post(self, user, **body):
        return handlers.outcomes_handler(ev("POST", qs={"as": user}, body={"field_id": "f1", **body}), None)

    def test_outcome_rules(self):
        night = self.night_today()
        # nothing live recorded yet -> refused; simulated rows never count
        self.assertEqual(self.post("farmer", night=night, result="none")["statusCode"], 400)
        self.assess(sim="1", base="1", cloud="5", wind="1", dewdep="6", alert="1")
        self.assertEqual(self.post("farmer", night=night, result="none")["statusCode"], 400)
        self._live_row()
        self.assertEqual(self.post("family", night=night, result="none")["statusCode"], 403)
        self.assertEqual(self.post("farmer", night=night, result="hail")["statusCode"], 400)
        self.assertEqual(self.post("farmer", night="not-a-date", result="none")["statusCode"], 400)
        future = (dt.date.fromisoformat(night) + dt.timedelta(days=5)).isoformat()
        self.assertEqual(self.post("farmer", night=future, result="none")["statusCode"], 400)
        self.assertEqual(self.post("farmer", night=night, result="frost")["statusCode"], 200)

    def test_scoreboard_counts_only_reported_live_nights(self):
        import json
        night = self.night_today()
        self._live_row("RED")
        self.post("farmer", night=night, result="frost")
        d = json.loads(handlers.history_handler(ev(qs={"as": "farmer"}, path=self.P), None)["body"])
        self.assertEqual(d["scoreboard"]["RED"], {"nights": 1, "frost": 1, "light": 0, "none": 0})
        self.assertEqual(d["scoreboard"]["GREEN"]["nights"], 0)
        self.assertEqual(d["nights"][0]["outcome"], "frost")
        self.assertTrue(d["can_report"])

    def test_field_contacts_and_language_validation(self):
        base = {"field_id": "n1", "crop": "wheat", "terrain": "flat", "lat": 30.9, "lon": 76.5,
                "sowing_date": (dt.date.today() - dt.timedelta(days=40)).isoformat()}
        bad = handlers.fields_handler(ev("POST", qs={"as": "farmer"}, body={**base, "lang": "fr"}), None)
        self.assertEqual(bad["statusCode"], 400)
        ok = handlers.fields_handler(ev("POST", qs={"as": "farmer"},
              body={**base, "lang": "pa", "farmer_name": "  Gurpreet   Singh ", "backup_name": "Harjit"}), None)
        self.assertEqual(ok["statusCode"], 201)
        item = self.b.table("FIELDS_TABLE").get_item(Key={"field_id": "n1"})["Item"]
        self.assertEqual((item["lang"], item["farmer_name"]), ("pa", "Gurpreet Singh"))

    def test_alert_goes_to_contacts_in_field_language(self):
        item = self.b.table("FIELDS_TABLE").get_item(Key={"field_id": "f1"})["Item"]
        item.update(lang="hi", farmer_name="Gurpreet", backup_name="Harjit")
        self.b.table("FIELDS_TABLE").put_item(Item=item)
        self.assess(scenario="clear_calm_cold", alert="1")
        from tests.test_local import wait_for
        self.assertTrue(wait_for(lambda: len(self.b.outbox) >= 1))
        self.assertIn("To: Gurpreet", self.b.outbox[0]["message"])
        self.assertIn("पाला", self.b.outbox[0]["message"])
        self.assertTrue(wait_for(lambda: len(self.b.outbox) >= 2))
        self.assertIn("To: Harjit", self.b.outbox[1]["message"])


if __name__ == "__main__":
    unittest.main()
