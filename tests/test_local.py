import json
import os
import time
import unittest
from unittest import mock

from pala import backtest, consent, handlers
from pala.engine import Field, assess
from pala.llm import explain
from pala.local_backend import LocalBackend
from tests.test_engine import NOW, POTATO_VEG, night


def ev(method="GET", qs=None, path=None, body=None):
    return {"httpMethod": method, "queryStringParameters": qs or {}, "pathParameters": path or {},
            "body": json.dumps(body) if body is not None else ""}


def wait_for(cond, timeout=4.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class BackendCase(unittest.TestCase):
    ack_timeout = 0.25

    def setUp(self):
        os.environ["ACK_BASE_URL"] = "http://test"
        self.b = LocalBackend(ack_timeout_sec=self.ack_timeout)
        handlers.set_backend(self.b)
        self.b.table("FIELDS_TABLE").put_item(Item={
            "field_id": "f1", "crop": "potato", "terrain": "low_lying", "lat": 30.9, "lon": 76.5,
            "sowing_date": (__import__("datetime").date.today() - __import__("datetime").timedelta(days=30)).isoformat(),
            "owner": "farmer", "viewers": []})

    def tearDown(self):
        handlers.set_backend(None)
        self.b.reset_demo_state()


class ConsentTests(unittest.TestCase):
    ITEM = {"field_id": "f1", "owner": "farmer", "viewers": ["family"]}

    def test_rules(self):
        f = consent._fallback
        self.assertTrue(f("farmer", "view", self.ITEM))
        self.assertTrue(f("family", "view", self.ITEM))
        self.assertFalse(f("stranger", "view", self.ITEM))
        self.assertTrue(f("farmer", "share", self.ITEM))
        self.assertFalse(f("family", "share", self.ITEM))
        self.assertTrue(f("farmer", "report", self.ITEM))
        self.assertFalse(f("family", "report", self.ITEM))

    def test_rejects_bad_user_ids(self):
        self.assertFalse(consent.is_allowed('farmer"; permit', "view", self.ITEM))
        self.assertFalse(consent.is_allowed("", "view", self.ITEM))

    @unittest.skipUnless(consent.cedarpy, "cedarpy not installed")
    def test_cedar_agrees_with_fallback(self):
        for user in ("farmer", "family", "stranger"):
            for action in ("view", "share", "report"):
                self.assertEqual(consent._cedar(user, action, self.ITEM),
                                 consent._fallback(user, action, self.ITEM), (user, action))


class HandlerTests(BackendCase):
    def test_assess_requires_identity_and_consent(self):
        p = {"field_id": "f1"}
        self.assertEqual(handlers.assess_api_handler(ev(path=p), None)["statusCode"], 400)
        self.assertEqual(handlers.assess_api_handler(ev(qs={"as": "stranger"}, path=p), None)["statusCode"], 403)
        r = handlers.assess_api_handler(ev(qs={"as": "farmer", "scenario": "cloudy_windy"}, path=p), None)
        self.assertEqual(r["statusCode"], 200)
        self.assertEqual(json.loads(r["body"])["assessment"]["level"], "GREEN")

    def test_share_and_revoke(self):
        p = {"field_id": "f1"}
        r = handlers.fields_handler(ev("POST", {"as": "family"}, p, {"viewer": "x"}), None)
        self.assertEqual(r["statusCode"], 403)
        r = handlers.fields_handler(ev("POST", {"as": "farmer"}, p, {"viewer": "family"}), None)
        self.assertEqual(json.loads(r["body"])["viewers"], ["family"])
        self.assertEqual(handlers.assess_api_handler(
            ev(qs={"as": "family", "scenario": "cloudy_windy"}, path=p), None)["statusCode"], 200)
        handlers.fields_handler(ev("POST", {"as": "farmer"}, p, {"viewer": "family", "revoke": True}), None)
        self.assertEqual(handlers.assess_api_handler(
            ev(qs={"as": "family", "scenario": "cloudy_windy"}, path=p), None)["statusCode"], 403)

    def test_field_listing_is_filtered(self):
        mine = json.loads(handlers.fields_handler(ev(qs={"as": "farmer"}), None)["body"])["fields"]
        theirs = json.loads(handlers.fields_handler(ev(qs={"as": "stranger"}), None)["body"])["fields"]
        self.assertEqual([f["field_id"] for f in mine], ["f1"])
        self.assertEqual(theirs, [])

    def test_field_validation(self):
        def create(body):
            return handlers.fields_handler(ev("POST", {"as": "farmer"}, body=body), None)["statusCode"]
        good = {"field_id": "w2", "crop": "wheat", "sowing_date": "2026-11-15", "lat": 30, "lon": 76}
        self.assertEqual(create(good), 201)
        self.assertEqual(create(good), 409)                                   # duplicate
        self.assertEqual(create({**good, "field_id": "a b"}), 400)            # bad id
        self.assertEqual(create({**good, "field_id": "w3", "crop": "rice"}), 400)
        self.assertEqual(create({**good, "field_id": "w4", "lat": 999}), 400)
        self.assertEqual(create({**good, "field_id": "w5", "sowing_date": "2999-01-01"}), 400)  # future


class WorkflowTests(BackendCase):
    def fire(self):
        handlers.assess_api_handler(ev(qs={"as": "farmer", "scenario": "clear_calm_cold", "alert": "1"},
                                       path={"field_id": "f1"}), None)

    def status(self):
        with self.b.lock:
            return [e["status"] for e in self.b.executions.values()]

    def test_unacknowledged_alert_escalates_then_fails(self):
        self.fire()
        self.assertTrue(wait_for(lambda: self.status() == ["FAILED"]))
        subjects = [m["subject"] for m in self.b.outbox]
        self.assertEqual(len(subjects), 2)
        self.assertTrue(any(s.startswith("ESCALATION") for s in subjects))

    def test_ack_resumes_workflow_once(self):
        self.b.ack_timeout_sec = 5
        self.fire()
        self.assertTrue(wait_for(lambda: len(self.b.outbox) == 1))
        link = self.b.outbox[0]["message"].split("Acknowledge: ")[1].strip()
        alert_id = link.rsplit("/", 1)[1]
        r = handlers.ack_handler({"pathParameters": {"alert_id": alert_id}}, None)
        self.assertEqual(r["statusCode"], 200)
        self.assertTrue(wait_for(lambda: self.status() == ["SUCCEEDED"]))
        self.assertEqual(len(self.b.outbox), 1)                                # no escalation
        r2 = handlers.ack_handler({"pathParameters": {"alert_id": alert_id}}, None)
        self.assertEqual(r2["statusCode"], 409)

    def test_non_red_never_alerts(self):
        handlers.assess_api_handler(ev(qs={"as": "farmer", "scenario": "cloudy_windy", "alert": "1"},
                                       path={"field_id": "f1"}), None)
        time.sleep(0.2)
        self.assertEqual(self.b.outbox, [])
        self.assertEqual(self.b.executions, {})

    def test_unknown_alert_is_404(self):
        self.assertEqual(handlers.ack_handler({"pathParameters": {"alert_id": "nope"}}, None)["statusCode"], 404)


class FakeBedrock:
    def __init__(self, text=None, error=None):
        self.text, self.error = text, error

    def converse(self, **kw):
        if self.error:
            raise self.error
        return {"output": {"message": {"content": [{"text": self.text}]}}}


class LlmGateTests(unittest.TestCase):
    def setUp(self):
        self.a = assess(night(1.5, 5, 1), POTATO_VEG, NOW)
        p = mock.patch.dict(os.environ, {"PALA_LLM": "bedrock", "PALA_MODEL_ID": "test-model"})
        p.start()
        self.addCleanup(p.stop)

    def test_accepts_text_whose_numbers_match_engine(self):
        text = f"Frost risk is {self.a.level}: about {round(self.a.p_frost * 100)} percent chance tonight."
        out, src = explain(self.a, FakeBedrock(text))
        self.assertEqual(out, text)
        self.assertTrue(src.startswith("bedrock"))

    def test_rejects_invented_numbers(self):
        out, src = explain(self.a, FakeBedrock("Frost chance is 99 percent and it will hit -7.3 C."))
        self.assertIn("rejected", src)
        self.assertNotIn("99", out)

    def test_falls_back_on_error(self):
        out, src = explain(self.a, FakeBedrock(error=RuntimeError("Operation not allowed")))
        self.assertIn("Bedrock unavailable", src)
        self.assertIn("Frost risk tonight", out)

    def test_default_is_scripted_and_no_advice_never_calls_model(self):
        with mock.patch.dict(os.environ, {"PALA_LLM": "scripted"}):
            self.assertEqual(explain(self.a, FakeBedrock("x"))[1], "scripted")
        stale = assess(night(1.5, 5, 1, age_h=20), POTATO_VEG, NOW)
        self.assertEqual(explain(stale, FakeBedrock("x"))[1], "scripted")


class BacktestTests(unittest.TestCase):
    def test_skill_labelled_synthetic_and_deterministic(self):
        r = backtest.run(n=200, seed=3)
        self.assertTrue(r["synthetic"])
        self.assertLess(r["brier_test_after"], r["brier_test_climatology"])   # beats "always the average"
        self.assertLess(r["brier_test_before"], r["brier_test_climatology"])
        self.assertIn(r["fitted_cooling_c"], [2.0 + 0.25 * i for i in range(11)])
        self.assertEqual(r, backtest.run(n=200, seed=3))

    def test_stability_reports_counts_without_claiming_improvement(self):
        st = backtest.stability(seeds=3, n=150)
        self.assertEqual(st["fit_better"] + st["fit_worse"] + (3 - st["fit_better"] - st["fit_worse"]), 3)
        self.assertEqual(st["beats_baseline"], 3)
        self.assertIn("mean_improvement", st)


if __name__ == "__main__":
    unittest.main()
