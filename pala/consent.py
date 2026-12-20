"""Consent: who may view or share a field.

If the `cedarpy` package is installed, decisions are made by the Cedar engine
(AWS open source) evaluating policies/pala.cedar. Otherwise a plain-Python
function with the SAME two rules is used. `engine_name()` says which is active,
and the UI shows it, so the demo never claims Cedar when it is not running.

IDENTITY IS SIMULATED in this prototype: the caller names the user it is acting
as. In a real deployment the principal comes from an authenticated token
(Cognito) and Amazon Verified Permissions would hold the policies.
"""
from __future__ import annotations

import os

POLICY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "policies", "pala.cedar")

try:  # optional dependency
    import cedarpy  # type: ignore
except Exception:  # pragma: no cover - depends on environment
    cedarpy = None


def engine_name() -> str:
    return "Cedar (cedarpy)" if cedarpy else "built-in fallback (same rules as policies/pala.cedar)"


def _fallback(user: str, action: str, item: dict) -> bool:
    owner = item.get("owner", "farmer")
    viewers = list(item.get("viewers", []))
    if action == "view":
        return user == owner or user in viewers
    if action in ("share", "report"):
        return user == owner
    return False


def _cedar(user: str, action: str, item: dict) -> bool:
    with open(POLICY_PATH, encoding="utf-8") as f:
        policies = f.read()
    ent = lambda t, i: {"__entity": {"type": t, "id": i}}  # noqa: E731
    entities = [
        {"uid": {"type": "User", "id": user}, "attrs": {}, "parents": []},
        {"uid": {"type": "Field", "id": item["field_id"]},
         "attrs": {"owner": ent("User", item.get("owner", "farmer")),
                   "viewers": [ent("User", v) for v in item.get("viewers", [])]},
         "parents": []},
    ]
    request = {"principal": f'User::"{user}"', "action": f'Action::"{action}"',
               "resource": f'Field::"{item["field_id"]}"', "context": {}}
    return bool(cedarpy.is_authorized(request, policies, entities).allowed)


def is_allowed(user: str, action: str, item: dict) -> bool:
    if not user or not user.replace("_", "").replace("-", "").isalnum():
        return False
    return _cedar(user, action, item) if cedarpy else _fallback(user, action, item)
