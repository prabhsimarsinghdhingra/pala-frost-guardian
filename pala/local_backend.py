"""In-process stand-ins for DynamoDB, SNS and Step Functions.

The SAME Lambda handlers (pala/handlers.py) run against this backend when
AWS is not available, so local behaviour mirrors the cloud design:
  - tables:   thread-safe dict tables with put_item / get_item / scan (JSON-persisted)
  - sns:      publish() appends to an outbox the UI shows as the "alert inbox"
  - stepfunctions: start_execution() runs the alert state machine in a thread:
        NotifyFarmer (waits for ack token) --timeout--> EscalateToContact --timeout--> Unacknowledged
    send_task_success(token) resumes it, exactly like the task-token pattern.
This is a SIMULATION of those services, not the services themselves.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from decimal import Decimal


def _plain(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError(type(o))


class LocalTable:
    """Dict-backed table. With `sort_key` it behaves like a DynamoDB table with a composite key
    (partition = key, sort = sort_key): put_item upserts per (key, sort), query() lists one partition
    newest-sort-first."""

    def __init__(self, name: str, key: str, store: "LocalBackend", sort_key: str | None = None,
                 cap: int = 1000):
        self.name, self.key, self.sort_key, self.cap, self._store = name, key, sort_key, cap, store
        self.rows: dict[str, dict] = {}

    def _k(self, item) -> str:
        if self.sort_key:
            return f"{item[self.key]}\x00{item[self.sort_key]}"
        return str(item[self.key])

    def put_item(self, Item):
        with self._store.lock:
            self.rows[self._k(Item)] = Item
            if self.sort_key and len(self.rows) > self.cap:        # keep the newest rows only
                for k in sorted(self.rows, key=lambda k: str(self.rows[k][self.sort_key]))[:len(self.rows) - self.cap]:
                    del self.rows[k]
            self._store.save()

    def get_item(self, Key):
        with self._store.lock:
            item = self.rows.get(self._k(Key))
            return {"Item": item} if item is not None else {}

    def scan(self):
        with self._store.lock:
            return {"Items": list(self.rows.values())}

    def query(self, partition: str, limit: int = 100) -> list[dict]:
        with self._store.lock:
            items = [r for r in self.rows.values() if str(r[self.key]) == str(partition)]
        items.sort(key=lambda r: str(r[self.sort_key]), reverse=True)
        return items[:limit]


class _Sns:
    def __init__(self, store): self._s = store

    def publish(self, TopicArn, Subject, Message):
        msg = {"id": uuid.uuid4().hex[:8], "ts": time.time(), "subject": Subject, "message": Message}
        with self._s.lock:
            self._s.outbox.append(msg)
        print(f"[alert] {Subject}")
        return {"MessageId": msg["id"]}


class ExecutionAlreadyExists(Exception):
    pass


class _Sfn:
    class exceptions:                       # mimics boto3 client.exceptions
        ExecutionAlreadyExists = ExecutionAlreadyExists

    def __init__(self, store): self._s = store

    def start_execution(self, stateMachineArn, name, input):
        s = self._s
        with s.lock:
            if name in s.executions:
                raise ExecutionAlreadyExists(name)
            ex = {"name": name, "status": "RUNNING", "started": time.time(), "events": [], "input": json.loads(input)}
            s.executions[name] = ex
        threading.Thread(target=s.run_workflow, args=(ex,), daemon=True).start()
        return {"executionArn": f"local:{name}"}

    def send_task_success(self, taskToken, output):
        s = self._s
        with s.lock:
            waiter = s.waiters.pop(taskToken, None)
        if waiter is None:
            raise RuntimeError("TaskDoesNotExist: token unknown or already completed")
        waiter["output"] = json.loads(output)
        waiter["event"].set()
        return {}


class LocalBackend:
    def __init__(self, ack_timeout_sec: float = 120.0, persist_path: str | None = None):
        self.lock = threading.RLock()
        self.ack_timeout_sec = ack_timeout_sec
        self.persist_path = persist_path
        self.tables = {
            "FIELDS_TABLE": LocalTable("fields", "field_id", self),
            "ASSESSMENTS_TABLE": LocalTable("assessments", "field_id", self, sort_key="ts", cap=500),
            "OUTCOMES_TABLE": LocalTable("outcomes", "field_id", self, sort_key="night"),
            "ALERTS_TABLE": LocalTable("alerts", "alert_id", self),
        }
        self.outbox: list[dict] = []
        self.executions: dict[str, dict] = {}
        self.waiters: dict[str, dict] = {}
        self._sns, self._sfn = _Sns(self), _Sfn(self)
        self._load()

    # --- handler-facing API -------------------------------------------------
    def table(self, env_name: str) -> LocalTable:
        return self.tables[env_name]

    def boto(self, kind: str, name: str):
        if (kind, name) == ("client", "sns"):
            return self._sns
        if (kind, name) == ("client", "stepfunctions"):
            return self._sfn
        raise KeyError(f"local backend has no {kind} {name}")

    # --- persistence (fields only: they are the user's data) ------------------
    def _load(self):
        for env, path in self._paths().items():
            if os.path.exists(path):
                try:
                    with open(path, encoding="utf-8") as f:
                        self.tables[env].rows = json.load(f)
                except Exception:
                    pass

    def _paths(self) -> dict:
        if not self.persist_path:
            return {}
        return {"FIELDS_TABLE": self.persist_path, "OUTCOMES_TABLE": self.persist_path + ".outcomes"}

    def save(self):
        for env, path in self._paths().items():
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.tables[env].rows, f, default=_plain)
            os.replace(tmp, path)

    # --- the alert state machine ---------------------------------------------
    def _log(self, ex, state, detail=""):
        with self.lock:
            ex["events"].append({"ts": time.time(), "state": state, "detail": detail})

    def _step(self, ex, state, stage) -> bool:
        from . import handlers
        token = uuid.uuid4().hex
        waiter = {"event": threading.Event(), "output": None}
        with self.lock:
            self.waiters[token] = waiter
        self._log(ex, state, f"waiting up to {self.ack_timeout_sec:g}s for acknowledgement")
        with self.lock:
            ex["current"] = {"state": state, "stage": stage, "started": time.time(),
                             "deadline": time.time() + self.ack_timeout_sec}
        handlers.notify_handler({"token": token, "field_id": ex["input"]["field_id"],
                                 "summary": ex["input"].get("summary", ""), "stage": stage}, None)
        got = waiter["event"].wait(self.ack_timeout_sec)
        if not got:
            with self.lock:
                self.waiters.pop(token, None)
            self._log(ex, state, "timed out (States.Timeout)")
        else:
            self._log(ex, state, "acknowledged")
        return got

    def run_workflow(self, ex):
        if self._step(ex, "NotifyFarmer", "primary") or self._step(ex, "EscalateToContact", "escalation"):
            self._finish(ex, "SUCCEEDED", "Acknowledged")
        else:
            self._finish(ex, "FAILED", "UnacknowledgedAlert: no acknowledgement after escalation")

    def _finish(self, ex, status, detail):
        with self.lock:
            ex["status"] = status
            ex["current"] = None
        self._log(ex, "Acknowledged" if status == "SUCCEEDED" else "UnacknowledgedAlert", detail)

    def reset_demo_state(self):
        with self.lock:
            self.outbox.clear()
            self.executions.clear()
            for w in self.waiters.values():
                w["event"].set()            # release any sleeping workflow threads
            self.waiters.clear()
            self.tables["ALERTS_TABLE"].rows.clear()
            self.tables["ASSESSMENTS_TABLE"].rows.clear()
            self.tables["OUTCOMES_TABLE"].rows.clear()
            self.save()
