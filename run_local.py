#!/usr/bin/env python3
"""Run Pala locally with no AWS account and no installs (Python 3.9+ standard library only).

    python run_local.py                  # http://127.0.0.1:8000
    python run_local.py --ack-timeout 30 # escalate after 30 s without acknowledgement (good for demos)

It serves the same UI and runs the SAME handlers as the AWS deployment, against in-process
stand-ins for DynamoDB, SNS and Step Functions (pala/local_backend.py).
"""
import argparse
import datetime as dt
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pala import backtest, consent, handlers  # noqa: E402
from pala.local_backend import LocalBackend  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
MAX_BODY = 10_000


def seed_demo_field(backend: LocalBackend) -> None:
    t = backend.table("FIELDS_TABLE")
    have = t.get_item(Key={"field_id": "demo-potato-ropar"}).get("Item")
    if have:
        if "farmer_name" not in have:               # upgrade a field saved by an older version
            have.update(lang="en", farmer_name="Gurpreet", backup_name="Harjit (neighbour)")
            t.put_item(Item=have)
        return
    sowing = (dt.datetime.now(IST).date() - dt.timedelta(days=38)).isoformat()   # vegetative stage
    t.put_item(Item={"field_id": "demo-potato-ropar", "crop": "potato", "terrain": "low_lying",
                     "lat": 30.97, "lon": 76.53, "sowing_date": sowing,
                     "owner": "farmer", "viewers": [], "lang": "en",
                     "farmer_name": "Gurpreet", "backup_name": "Harjit (neighbour)"})


class App(BaseHTTPRequestHandler):
    backend: LocalBackend = None
    _bt_cache = None
    _bt_lock = threading.Lock()

    def log_message(self, fmt, *args):           # quieter console
        if "/api/" not in self.path:
            sys.stderr.write("%s %s\n" % (self.command, self.path))

    # -- plumbing ---------------------------------------------------------------
    def _send(self, code, body, ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, default=str)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _send_lambda(self, r):
        self._send(r["statusCode"], r["body"], r.get("headers", {}).get("content-type", "application/json"))

    def _event(self, method, parts, qs, body):
        return {"httpMethod": method, "queryStringParameters": {k: v[0] for k, v in qs.items()},
                "pathParameters": parts, "body": body}

    def _dispatch(self, method):
        u = urlparse(self.path)
        segs = [s for s in u.path.split("/") if s]
        qs = parse_qs(u.query)
        body = ""
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "body too large"})
            body = self.rfile.read(n).decode("utf-8", "replace")
        b = self.backend
        try:
            if method == "GET" and not segs:
                return self._send_lambda(handlers.web_handler({}, None))
            if method == "GET" and segs == ["scenarios"]:
                return self._send_lambda(handlers.scenarios_handler({}, None))
            if method == "GET" and len(segs) == 2 and segs[0] == "assess":
                return self._send_lambda(handlers.assess_api_handler(
                    self._event(method, {"field_id": segs[1]}, qs, body), None))
            if segs and segs[0] == "fields" and len(segs) == 1 and method in ("GET", "POST"):
                return self._send_lambda(handlers.fields_handler(self._event(method, {}, qs, body), None))
            if method == "POST" and len(segs) == 3 and segs[0] == "fields" and segs[2] == "share":
                return self._send_lambda(handlers.fields_handler(
                    self._event(method, {"field_id": segs[1]}, qs, body), None))
            if method == "GET" and len(segs) == 2 and segs[0] == "history":
                return self._send_lambda(handlers.history_handler(
                    self._event(method, {"field_id": segs[1]}, qs, body), None))
            if method == "POST" and segs == ["outcomes"]:
                return self._send_lambda(handlers.outcomes_handler(self._event(method, {}, qs, body), None))
            if method == "GET" and len(segs) == 2 and segs[0] == "ack":
                return self._send_lambda(handlers.ack_handler(
                    self._event(method, {"alert_id": segs[1]}, qs, body), None))
            # ---- local-only helper endpoints -------------------------------------
            if method == "GET" and segs == ["api", "config"]:
                return self._send(200, {"mode": "local", "ack_timeout_sec": b.ack_timeout_sec,
                                        "policy_engine": consent.engine_name(),
                                        "llm": os.environ.get("PALA_LLM", "scripted")})
            if method == "GET" and segs == ["api", "outbox"]:
                with b.lock:
                    return self._send(200, {"messages": list(reversed(b.outbox))[:20]})
            if method == "GET" and segs == ["api", "executions"]:
                with b.lock:
                    exs = sorted(b.executions.values(), key=lambda e: -e["started"])[:10]
                    return self._send(200, {"executions": json.loads(json.dumps(exs))})
            if method == "GET" and segs == ["api", "backtest"]:
                with App._bt_lock:
                    if App._bt_cache is None:
                        App._bt_cache = backtest.run(stability_seeds=8)
                return self._send(200, App._bt_cache)
            if method == "POST" and segs == ["api", "reset"]:
                b.reset_demo_state()
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not found"})
        except Exception as e:                      # never leak a traceback to the browser
            sys.stderr.write(f"error handling {method} {self.path}: {type(e).__name__}: {e}\n")
            return self._send(500, {"error": "internal error", "type": type(e).__name__})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--ack-timeout", type=float, default=120.0,
                    help="seconds before an unacknowledged alert escalates (default 120)")
    ap.add_argument("--data", default=os.path.join(ROOT, "pala-data.json"), help="where fields are saved")
    args = ap.parse_args()

    os.environ["ACK_BASE_URL"] = f"http://{args.host}:{args.port}"
    backend = LocalBackend(ack_timeout_sec=args.ack_timeout, persist_path=args.data)
    handlers.set_backend(backend)
    seed_demo_field(backend)
    App.backend = backend

    srv = ThreadingHTTPServer((args.host, args.port), App)
    print(f"Pala running locally at http://{args.host}:{args.port}")
    print(f"  policy engine: {consent.engine_name()}")
    print(f"  alerts escalate after {args.ack_timeout:g}s without acknowledgement")
    print("  Ctrl+C to stop")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
