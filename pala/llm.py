"""Explanation text, with an optional Bedrock backend that is GATED by the number checker.

Default is the deterministic scripted explanation. Set PALA_LLM=bedrock (plus
PALA_MODEL_ID, optionally PALA_BEDROCK_REGION) to ask a Bedrock model to phrase
it. The model output is accepted only if every number in it traces back to the
engine; otherwise (or on any error) we fall back to the scripted text.
The LLM never computes risk.
"""
from __future__ import annotations

import os

from .engine import Assessment
from .explain import check_numbers, scripted_explanation


def _prompt(a: Assessment) -> str:
    return (
        "You write one short, plain-language frost advisory (max 3 sentences) for a farmer.\n"
        "Use ONLY these facts and numbers. Do not add, round or compute any other number.\n"
        f"- Risk level: {a.level}\n"
        f"- Chance canopy reaches the damage threshold tonight: {round(a.p_frost * 100)} percent\n"
        f"- Damage threshold: {a.threshold_c:.1f} C\n"
        f"- Likely canopy minimum: {a.canopy_min_p50:.1f} C\n"
        f"- Forecast data age: {a.data_age_h:.1f} hours (source: {a.source})\n"
    )


def _bedrock_text(a: Assessment, client=None) -> str:
    if client is None:
        import boto3
        client = boto3.client("bedrock-runtime", region_name=os.environ.get("PALA_BEDROCK_REGION", "us-east-1"))
    resp = client.converse(
        modelId=os.environ["PALA_MODEL_ID"],
        messages=[{"role": "user", "content": [{"text": _prompt(a)}]}],
        inferenceConfig={"maxTokens": 200, "temperature": 0.2})
    return resp["output"]["message"]["content"][0]["text"].strip()


def explain(a: Assessment, client=None) -> tuple[str, str]:
    """Return (text, source) where source says what produced the text."""
    scripted = scripted_explanation(a)
    if os.environ.get("PALA_LLM", "scripted") != "bedrock" or a.status != "ADVICE":
        return scripted, "scripted"
    try:
        text = _bedrock_text(a, client)
    except Exception as e:
        return scripted, f"scripted (Bedrock unavailable: {type(e).__name__})"
    ok, bad = check_numbers(text, a)
    if not ok:
        return scripted, f"scripted (Bedrock text rejected, unsupported numbers: {', '.join(bad)})"
    return text, "bedrock (numbers verified against engine)"
