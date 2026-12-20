"""Lambda entry points (API Gateway / EventBridge / Step Functions).

The same functions run in two places:
  - AWS: boto3 backs the tables, SNS and Step Functions.
  - Locally: set_backend(LocalBackend(...)) swaps in in-process stand-ins (pala/local_backend.py).
boto3 is imported lazily, so nothing here needs AWS libraries to import or test.

Routes
  GET  /assess/{field_id}?as=<user>[&scenario=..|&sim=1&base=..&cloud=..][&alert=1]   4-night assessment
  GET  /history/{field_id}?as=<user>                          past assessments + reported outcomes + scoreboard
  POST /outcomes?as=<user>  {"field_id","night","result"}     owner reports what happened (frost|light|none)
  GET  /fields?as=<user>                                       fields the user may see
  POST /fields?as=<user>                                       create a field (caller becomes owner)
  POST /fields/{field_id}/share?as=<user>  {"viewer": "...", "revoke": false}
  GET  /ack/{alert_id}                                         acknowledge an alert (resumes the workflow)
Internal: assess_handler (scheduled), notify_handler (workflow task).
Identity (`as`) is SIMULATED; see pala/consent.py.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import uuid
from decimal import Decimal

from . import consent
from . import i18n
from .data import current_night_date, fetch_nights
from .engine import Assessment, Field, Forecast, assess
from .llm import explain
from .planner import plan
from .scenarios import SCENARIOS, build as build_scenario, build_params, clamp_params, params_of
from .thresholds import THRESHOLDS_C, stage_for, threshold_for
from .engine import LOW_LYING_EXTRA_C

BACKEND = None          # set by set_backend() for local runs
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def set_backend(b) -> None:
    global BACKEND
    BACKEND = b


def _boto(kind: str, name: str):
    if BACKEND is not None:
        return BACKEND.boto(kind, name)
    import boto3
    return getattr(boto3, kind)(name)


def _table(env: str):
    if BACKEND is not None:
        return BACKEND.table(env)
    return _boto("resource", "dynamodb").Table(os.environ[env])


def _to_ddb(obj):
    return json.loads(json.dumps(obj, default=str), parse_float=Decimal)


def _plain(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    return str(o)


def _resp(code: int, body, ctype: str = "application/json") -> dict:
    text = body if isinstance(body, str) else json.dumps(body, default=_plain)
    return {"statusCode": code, "headers": {"content-type": ctype}, "body": text}


def _qs(event) -> dict:
    return event.get("queryStringParameters") or {}


def _body(event) -> dict:
    raw = event.get("body")
    if not raw:
        return {}
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _field_from_item(item: dict, today: dt.date) -> Field:
    sowing = dt.date.fromisoformat(item["sowing_date"])
    das = (today - sowing).days
    stage = stage_for(item["crop"], das)
    return Field(item["crop"], stage, threshold_for(item["crop"], stage), item.get("terrain", "flat"))


def _assessment_dict(a: Assessment) -> dict:
    return {k: v for k, v in a.__dict__.items() if k != "member_minima"}


NIGHTS = 4
OUTCOMES = ("frost", "light", "none")


def _lang_of(item: dict) -> str:
    return item.get("lang") if item.get("lang") in i18n.LANGS else "en"


def _night_entry(a: Assessment, fc: Forecast, fld: Field, now: float, date: str, tonight: bool) -> dict:
    actions = plan(fc, fld, now)
    for r in actions:
        r["label"] = {lg: i18n.action_label(r["action"], lg) for lg in i18n.LANGS}
        r["timing"] = {lg: i18n.action_timing(r["action"], lg) for lg in i18n.LANGS}
    entry = {
        "date": date,
        "assessment": _assessment_dict(a),
        "headline": {lg: i18n.headline(a, lg) for lg in i18n.LANGS},
        "explanations": {lg: i18n.explanation(a, lg) for lg in i18n.LANGS},
        "actions": actions,
    }
    if tonight:
        text, src = explain(a)                       # optional Bedrock text, gated by the number checker
        if not src.startswith("scripted"):
            entry["explanations"]["en"] = text
        entry["explanation_source"] = src if not src.startswith("scripted") else "scripted"
    return entry


def _missing_night(fld: Field, now: float, date: str, why: str, source: str) -> tuple[Assessment, Forecast]:
    fc = Forecast([], 0.0, source)
    a = assess(fc, fld, now)
    if why:
        a.reasons.append(why)
    return a, fc


def run_one(item: dict, scenario: str | None = None, start_alert: bool = True,
            sim: dict | None = None, persist: bool | None = None) -> dict:
    """Assess tonight plus the next nights.

    scenario: a named preset; sim: slider params (what-if). Both are SIMULATED and labelled so.
    persist: write an audit row. Default: live runs and demo alerts only (slider previews are not stored).
    """
    now = time.time()
    now_local = dt.datetime.now(IST).replace(tzinfo=None)
    today = now_local.date()
    night0 = current_night_date(now_local)
    fld = _field_from_item(item, today)
    simulated = bool(scenario or sim is not None)
    params = None
    nights = []
    if simulated:
        params = clamp_params(sim) if sim is not None else params_of(scenario)
        label = "what-if" if sim is not None else f"scenario: {SCENARIOS[scenario]['label']}"
        for k in range(NIGHTS):
            fc = build_params(params, now, night=k, label=label)
            nights.append((str(night0 + dt.timedelta(days=k)), fc, None))
    else:
        fetched, err = {}, None
        try:
            fetched = dict(fetch_nights(float(item["lat"]), float(item["lon"]), NIGHTS))
        except Exception as e:  # network or format failure -> refuse, never guess
            err = f"Weather source unavailable (fetch failed: {type(e).__name__})."
        for k in range(NIGHTS):
            d = str(night0 + dt.timedelta(days=k))
            if d in fetched:
                nights.append((d, fetched[d], None))
            else:
                nights.append((d, Forecast([], 0.0, "no forecast for this night"),
                               err or "No forecast data for this night yet."))
    entries = []
    for k, (date, fc, why) in enumerate(nights):
        a = assess(fc, fld, now)
        if why:
            a.reasons.append(why)
        entries.append(_night_entry(a, fc, fld, now, date, tonight=(k == 0)))
        if k == 0:
            tonight_a = a
    t0 = entries[0]
    result = {
        "field_id": item["field_id"], "crop": fld.crop, "stage": fld.stage, "terrain": fld.terrain,
        "simulated": simulated, "sim_params": params, "night": nights[0][0],
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
        "nights": entries,
        # tonight's fields at the top level (backwards compatible with the first UI)
        "assessment": t0["assessment"], "headline": t0["headline"], "explanations": t0["explanations"],
        "explanation": t0["explanations"]["en"], "explanation_source": t0.get("explanation_source", "scripted"),
        "actions": t0["actions"],
    }
    if persist is None:
        persist = (not simulated) or start_alert
    if persist:
        a0 = t0["assessment"]
        _table("ASSESSMENTS_TABLE").put_item(Item=_to_ddb({
            "field_id": item["field_id"], "ts": result["ts"], "ttl": int(now) + 30 * 86400,
            "night": result["night"], "simulated": simulated, "status": a0["status"], "level": a0["level"],
            "p_frost": a0["p_frost"], "canopy_min_p50": a0["canopy_min_p50"],
            "threshold_c": a0["threshold_c"], "data_age_h": a0["data_age_h"], "source": a0["source"],
            "crop": fld.crop, "stage": fld.stage, "headline": t0["headline"]["en"]}))
    if start_alert and tonight_a.status == "ADVICE" and tonight_a.level == "RED":
        summary = i18n.alert_text(tonight_a, _lang_of(item), item.get("farmer_name") or item["field_id"])
        _start_workflow(item["field_id"], summary, today, simulated=simulated)
    return result


def _start_workflow(field_id: str, summary: str, today: dt.date, simulated: bool = False) -> None:
    sfn = _boto("client", "stepfunctions")
    name = f"{field_id}-{today.isoformat()}"            # one alert workflow per field per night
    if simulated:
        name += f"-sim-{int(time.time() * 1000)}"       # demos may fire repeatedly
    try:
        sfn.start_execution(
            stateMachineArn=os.environ.get("STATE_MACHINE_ARN", "local"),
            name=name,
            input=json.dumps({"field_id": field_id, "summary": summary}))
    except sfn.exceptions.ExecutionAlreadyExists:
        pass


# ---------------------------------------------------------------- scheduled
def assess_handler(event, context):
    fields = _table("FIELDS_TABLE")
    if isinstance(event, dict) and event.get("field_id"):
        item = fields.get_item(Key={"field_id": event["field_id"]}).get("Item")
        return run_one(item) if item else {"error": "unknown field"}
    out = [run_one(item) for item in fields.scan().get("Items", [])]
    return {"assessed": len(out)}


# ---------------------------------------------------------------- HTTP API
def assess_api_handler(event, context):
    fid = event["pathParameters"]["field_id"]
    qs = _qs(event)
    user = qs.get("as")
    if not user:
        return _resp(400, {"error": "missing 'as' user (simulated identity)"})
    item = _table("FIELDS_TABLE").get_item(Key={"field_id": fid}).get("Item")
    if not item:
        return _resp(404, {"error": "unknown field"})
    if not consent.is_allowed(user, "view", item):
        return _resp(403, {"error": f"'{user}' has not been given consent to view this field",
                           "policy_engine": consent.engine_name()})
    scenario = qs.get("scenario")
    if scenario and scenario not in SCENARIOS:
        return _resp(400, {"error": "unknown scenario", "allowed": list(SCENARIOS)})
    sim = clamp_params(qs) if qs.get("sim") == "1" else None
    return _resp(200, run_one(item, scenario=None if sim is not None else scenario,
                              start_alert=qs.get("alert") == "1", sim=sim))


def _public_field(item: dict, user: str) -> dict:
    out = {k: item.get(k) for k in ("field_id", "crop", "sowing_date", "terrain", "lat", "lon", "owner",
                                    "farmer_name", "backup_name")}
    out["lang"] = _lang_of(item)
    try:
        f = _field_from_item(item, dt.datetime.now(IST).date())
        out["stage"], out["threshold_c"] = f.stage, f.threshold_c
    except Exception:
        out["stage"], out["threshold_c"] = None, None
    if consent.is_allowed(user, "share", item):        # only the owner sees who it is shared with
        out["viewers"] = list(item.get("viewers", []))
    return out


def _validate_new_field(b: dict) -> tuple[dict | None, str | None]:
    fid = str(b.get("field_id", "")).strip()
    if not ID_RE.match(fid):
        return None, "field_id must be 1-40 letters, digits, '-' or '_'"
    crop = b.get("crop")
    if crop not in THRESHOLDS_C:
        return None, f"crop must be one of {sorted(THRESHOLDS_C)}"
    terrain = b.get("terrain", "flat")
    if terrain not in LOW_LYING_EXTRA_C:
        return None, f"terrain must be one of {sorted(LOW_LYING_EXTRA_C)}"
    try:
        lat, lon = float(b["lat"]), float(b["lon"])
    except (KeyError, TypeError, ValueError):
        return None, "lat and lon must be numbers"
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, "lat/lon out of range"
    try:
        sowing = dt.date.fromisoformat(str(b.get("sowing_date")))
        stage_for(crop, (dt.datetime.now(IST).date() - sowing).days)
    except ValueError:
        return None, "sowing_date must be a past date like 2026-11-10 that fits the crop's growth calendar"
    lang = b.get("lang", "en")
    if lang not in i18n.LANGS:
        return None, f"lang must be one of {list(i18n.LANGS)}"
    names = {}
    for k in ("farmer_name", "backup_name"):
        v = " ".join(str(b.get(k) or "").split())[:40]
        if any(ord(c) < 32 for c in v):
            return None, f"{k} contains control characters"
        names[k] = v
    return {"field_id": fid, "crop": crop, "terrain": terrain, "lat": lat, "lon": lon,
            "sowing_date": sowing.isoformat(), "lang": lang, **names}, None


def fields_handler(event, context):
    """GET /fields, POST /fields, POST /fields/{field_id}/share"""
    method = (event.get("httpMethod") or event.get("requestContext", {}).get("http", {}).get("method", "GET")).upper()
    user = _qs(event).get("as")
    if not user:
        return _resp(400, {"error": "missing 'as' user (simulated identity)"})
    fields = _table("FIELDS_TABLE")
    fid = (event.get("pathParameters") or {}).get("field_id")

    if fid:                                                       # share / revoke
        item = fields.get_item(Key={"field_id": fid}).get("Item")
        if not item:
            return _resp(404, {"error": "unknown field"})
        if not consent.is_allowed(user, "share", item):
            return _resp(403, {"error": "only the owner can change who a field is shared with",
                               "policy_engine": consent.engine_name()})
        b = _body(event)
        viewer = str(b.get("viewer", "")).strip()
        if not ID_RE.match(viewer) or viewer == item.get("owner"):
            return _resp(400, {"error": "viewer must be a different user id (letters, digits, - _)"})
        viewers = [v for v in item.get("viewers", []) if v != viewer]
        if not b.get("revoke"):
            viewers.append(viewer)
        item = {**item, "viewers": viewers}
        fields.put_item(Item=item)
        return _resp(200, _public_field(item, user))

    if method == "POST":                                          # create
        data, err = _validate_new_field(_body(event))
        if err:
            return _resp(400, {"error": err})
        if fields.get_item(Key={"field_id": data["field_id"]}).get("Item"):
            return _resp(409, {"error": "a field with that id already exists"})
        item = {**data, "owner": user, "viewers": []}
        fields.put_item(Item=_to_ddb(item))
        return _resp(201, _public_field(item, user))

    items = [i for i in fields.scan().get("Items", []) if consent.is_allowed(user, "view", i)]
    return _resp(200, {"fields": [_public_field(i, user) for i in sorted(items, key=lambda x: x["field_id"])],
                       "policy_engine": consent.engine_name()})


# ---------------------------------------------------------------- history / outcomes
def _query(env: str, field_id: str, limit: int = 100) -> list[dict]:
    if BACKEND is not None:
        return BACKEND.table(env).query(field_id, limit)
    from boto3.dynamodb.conditions import Key
    r = _table(env).query(KeyConditionExpression=Key("field_id").eq(field_id),
                          ScanIndexForward=False, Limit=limit)
    return r.get("Items", [])


def _scoreboard(rows: list[dict], outcomes: list[dict]) -> dict:
    """For nights with a reported outcome and a LIVE (non-simulated) assessment: what did each level see?"""
    live = {}
    for r in rows:                                   # rows are newest-first; keep the latest live run per night
        if not r.get("simulated") and r.get("status") == "ADVICE":
            live.setdefault(r["night"], r)
    board = {lv: {"nights": 0, "frost": 0, "light": 0, "none": 0} for lv in ("GREEN", "AMBER", "RED")}
    for o in outcomes:
        r = live.get(o["night"])
        if r and r["level"] in board and o["result"] in OUTCOMES:
            board[r["level"]]["nights"] += 1
            board[r["level"]][o["result"]] += 1
    return board


def history_handler(event, context):
    fid = event["pathParameters"]["field_id"]
    user = _qs(event).get("as")
    if not user:
        return _resp(400, {"error": "missing 'as' user (simulated identity)"})
    item = _table("FIELDS_TABLE").get_item(Key={"field_id": fid}).get("Item")
    if not item:
        return _resp(404, {"error": "unknown field"})
    if not consent.is_allowed(user, "view", item):
        return _resp(403, {"error": f"'{user}' has not been given consent to view this field",
                           "policy_engine": consent.engine_name()})
    rows = _query("ASSESSMENTS_TABLE", fid, 200)
    outcomes = _query("OUTCOMES_TABLE", fid, 200)
    seen, nights = set(), []
    for r in rows:                                   # newest first; one row per (night, simulated)
        k = (r.get("night"), bool(r.get("simulated")))
        if k not in seen:
            seen.add(k)
            nights.append(r)
    by_night = {o["night"]: o for o in outcomes}
    for r in nights:
        o = by_night.get(r.get("night"))
        r["outcome"] = o["result"] if o and not r.get("simulated") else None
    return _resp(200, {"field_id": fid, "nights": nights[:30], "scoreboard": _scoreboard(rows, outcomes),
                       "can_report": consent.is_allowed(user, "report", item),
                       "policy_engine": consent.engine_name()})


def outcomes_handler(event, context):
    user = _qs(event).get("as")
    if not user:
        return _resp(400, {"error": "missing 'as' user (simulated identity)"})
    b = _body(event)
    fid, night, result = str(b.get("field_id", "")), str(b.get("night", "")), b.get("result")
    item = _table("FIELDS_TABLE").get_item(Key={"field_id": fid}).get("Item") if ID_RE.match(fid) else None
    if not item:
        return _resp(404, {"error": "unknown field"})
    if not consent.is_allowed(user, "report", item):
        return _resp(403, {"error": "only the owner can report what happened",
                           "policy_engine": consent.engine_name()})
    if result not in OUTCOMES:
        return _resp(400, {"error": f"result must be one of {list(OUTCOMES)}"})
    try:
        nd = dt.date.fromisoformat(night)
    except ValueError:
        return _resp(400, {"error": "night must be a date like 2026-12-19"})
    if nd > dt.datetime.now(IST).date():
        return _resp(400, {"error": "that night has not happened yet"})
    rows = _query("ASSESSMENTS_TABLE", fid, 200)
    if not any(r.get("night") == night and not r.get("simulated") and r.get("status") == "ADVICE" for r in rows):
        return _resp(400, {"error": "no recorded LIVE assessment for that night; simulated runs cannot be scored"})
    out = {"field_id": fid, "night": night, "result": result, "reported_by": user,
           "reported_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    _table("OUTCOMES_TABLE").put_item(Item=_to_ddb(out))
    return _resp(200, out)


# ---------------------------------------------------------------- alert loop
def notify_handler(event, context):
    alert_id = uuid.uuid4().hex
    _table("ALERTS_TABLE").put_item(Item={
        "alert_id": alert_id, "token": event["token"], "field_id": event["field_id"],
        "stage": event["stage"], "ttl": int(time.time()) + 86400})
    link = f"{os.environ['ACK_BASE_URL']}/ack/{alert_id}"
    escalation = event["stage"] == "escalation"
    prefix = "ESCALATION (no reply from farmer) - " if escalation else ""
    to = ""
    try:                                        # contacts are optional; never block an alert on them
        item = _table("FIELDS_TABLE").get_item(Key={"field_id": event["field_id"]}).get("Item") or {}
        to = (item.get("backup_name") if escalation else item.get("farmer_name")) or ""
    except Exception:
        pass
    head = f"To: {to}\n" if to else ""
    _boto("client", "sns").publish(
        TopicArn=os.environ.get("TOPIC_ARN", "local"),
        Subject=f"{prefix}Pala frost alert: {event['field_id']}",
        Message=f"{head}{event.get('summary', '')}\n\nAcknowledge: {link}")
    return {"alert_id": alert_id}


def ack_handler(event, context):
    alert_id = event["pathParameters"]["alert_id"]
    item = _table("ALERTS_TABLE").get_item(Key={"alert_id": alert_id}).get("Item")
    if not item:
        return _resp(404, "Unknown or expired alert.", "text/plain")
    sfn = _boto("client", "stepfunctions")
    try:
        sfn.send_task_success(taskToken=item["token"],
                              output=json.dumps({"acknowledged_stage": item["stage"]}))
    except Exception as e:
        return _resp(409, f"Could not acknowledge ({type(e).__name__}); it may already be closed.", "text/plain")
    return _resp(200, "Acknowledged. Stay safe tonight.", "text/plain")


# ---------------------------------------------------------------- static / meta
def scenarios_handler(event, context):
    return _resp(200, {k: {"label": v["label"], "params": params_of(k)} for k, v in SCENARIOS.items()})


def web_handler(event, context):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "index.html")
    with open(path, encoding="utf-8") as f:
        return _resp(200, f.read(), "text/html; charset=utf-8")
