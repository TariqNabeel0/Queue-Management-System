"""Durable analytics for the single-process scheduler; never dispatches calls."""

import json
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path


def timestamp():
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def seconds_between(start, end):
    if not start or not end:
        return None
    try:
        return max(0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
    except (ValueError, TypeError):
        return None


def mask_phone(phone):
    return "••••" + phone[-4:] if phone else None


def decimal_text(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
        return str(number) if number.is_finite() and number >= 0 else None
    except (InvalidOperation, ValueError):
        return None


BILLING_FIELDS = ("model_credits", "provider_credits", "total_credits", "reported_cost")
DETAIL_FIELDS = (
    "provider_session_id", "agent_id", "agent_name", "provider_status", "provider_started_at",
    "provider_ended_at", "duration_sec", *BILLING_FIELDS, "disconnect_reason", "latency_ms",
    "last_sync_at", "organization_id",
)


class AnalyticsStore:
    def __init__(self, path):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=3000")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mode TEXT NOT NULL, user_id TEXT NOT NULL, phone TEXT, status TEXT NOT NULL,
                queued_at TEXT NOT NULL, dispatched_at TEXT, ended_at TEXT, queue_wait_sec REAL,
                provider_session_id TEXT UNIQUE, organization_id TEXT,
                agent_id TEXT, agent_name TEXT, provider_status TEXT,
                provider_started_at TEXT, provider_ended_at TEXT, duration_sec REAL,
                model_credits TEXT, provider_credits TEXT, total_credits TEXT, reported_cost TEXT,
                disconnect_reason TEXT, latency_ms REAL, completion_source TEXT, last_sync_at TEXT
            );
            CREATE INDEX IF NOT EXISTS calls_date ON calls(queued_at);
            CREATE TABLE IF NOT EXISTS organization_sessions (
                provider_session_id TEXT PRIMARY KEY, data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS webhook_events (
                id INTEGER PRIMARY KEY, at TEXT NOT NULL, session_id TEXT, status TEXT NOT NULL,
                duplicate INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS webhook_session ON webhook_events(session_id, status);
            CREATE TABLE IF NOT EXISTS api_events (
                id INTEGER PRIMARY KEY, at TEXT NOT NULL, operation TEXT NOT NULL, result TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS utilization (
                at TEXT NOT NULL, mode TEXT NOT NULL, occupied INTEGER NOT NULL, capacity INTEGER NOT NULL
            );
        """)

    def close(self):
        self.db.close()

    def interrupt_previous(self):
        with self.db:
            self.db.execute("UPDATE calls SET status='interrupted' WHERE status IN ('queued','active')")

    def submit(self, user, phone, mode, agent_id):
        with self.db:
            cursor = self.db.execute(
                """INSERT INTO calls(mode,user_id,phone,status,queued_at,agent_id)
                   VALUES(?,?,?,'queued',?,?)""",
                (mode, user, mask_phone(phone), timestamp(), agent_id or None),
            )
            return cursor.lastrowid

    def get(self, call_id):
        row = self.db.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
        return dict(row) if row else None

    def rows(self, mode=None):
        if mode:
            cursor = self.db.execute("SELECT * FROM calls WHERE mode=?", (mode,))
        else:
            cursor = self.db.execute("SELECT * FROM calls")
        return [dict(row) for row in cursor]

    def update(self, call_id, values):
        if not values:
            return
        allowed = set(DETAIL_FIELDS) | {"status", "dispatched_at", "ended_at", "queue_wait_sec", "completion_source"}
        if not set(values) <= allowed:
            raise ValueError("Unexpected analytics column")
        assignments = ",".join(f"{field}=?" for field in values)
        with self.db:
            self.db.execute(f"UPDATE calls SET {assignments} WHERE id=?", (*values.values(), call_id))

    def lifecycle(self, call):
        row = self.get(call["id"])
        if row is None:
            return
        values = {
            "status": call["status"], "dispatched_at": call["started_at"],
            "ended_at": call["ended_at"],
            "queue_wait_sec": seconds_between(row["queued_at"], call["started_at"]),
        }
        if row["mode"] == "simulation" and call["ended_at"]:
            values.update(duration_sec=seconds_between(call["started_at"], call["ended_at"]),
                          completion_source="simulation")
        self.update(call["id"], values)

    def provider_detail(self, call_id, data, source=None):
        # Sparse later responses cannot erase previously verified values.
        values = {key: data[key] for key in DETAIL_FIELDS if data.get(key) is not None}
        if source:
            values["completion_source"] = source
        self.update(call_id, values)

    def organization_upsert(self, data):
        session_id = data["provider_session_id"]
        old = self.db.execute("SELECT data FROM organization_sessions WHERE provider_session_id=?",
                              (session_id,)).fetchone()
        merged = json.loads(old["data"]) if old else {}
        merged.update({key: value for key, value in data.items() if value is not None})
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO organization_sessions VALUES(?,?)",
                            (session_id, json.dumps(merged)))

    def organization_rows(self, org_id):
        rows = [json.loads(row["data"]) for row in self.db.execute("SELECT data FROM organization_sessions")]
        return [row for row in rows if row.get("organization_id") == org_id]

    def webhook(self, session_id, status):
        duplicate = bool(session_id and status == "validated" and self.db.execute(
            "SELECT 1 FROM webhook_events WHERE session_id=? AND status='validated' LIMIT 1", (session_id,)
        ).fetchone())
        with self.db:
            self.db.execute("INSERT INTO webhook_events(at,session_id,status,duplicate) VALUES(?,?,?,?)",
                            (timestamp(), session_id, status, int(duplicate)))

    def webhook_stats(self):
        row = self.db.execute("""
            SELECT COUNT(*) AS received, COALESCE(SUM(status='validated'),0) AS validated,
                   COALESCE(SUM(status='rejected'),0) AS rejected,
                   COALESCE(SUM(duplicate),0) AS duplicates, MAX(at) AS latest_at
            FROM webhook_events
        """).fetchone()
        sources = dict(self.db.execute(
            "SELECT completion_source, COUNT(*) FROM calls WHERE completion_source IN ('webhook','polling') GROUP BY completion_source"
        ))
        return {**dict(row), "webhook_completions": sources.get("webhook", 0),
                "polling_completions": sources.get("polling", 0)}

    def api_event(self, operation, result):
        with self.db:
            self.db.execute("INSERT INTO api_events(at,operation,result) VALUES(?,?,?)",
                            (timestamp(), operation, result))
            self.db.execute("DELETE FROM api_events WHERE id < (SELECT MAX(id)-999 FROM api_events)")

    def provider_health(self):
        latest = self.db.execute("SELECT * FROM api_events ORDER BY id DESC LIMIT 1").fetchone()
        failures = self.db.execute("SELECT at,operation,result FROM api_events WHERE result!='ok' ORDER BY id DESC LIMIT 20")
        return {"latest": dict(latest) if latest else None, "failures": [dict(row) for row in failures]}

    def utilization(self, mode, occupied, capacity):
        with self.db:
            self.db.execute("INSERT INTO utilization VALUES(?,?,?,?)", (timestamp(), mode, occupied, capacity))

    def utilization_rows(self, mode, start, end):
        return [dict(row) for row in self.db.execute(
            "SELECT at,occupied,capacity FROM utilization WHERE mode=? AND at>=? AND at<? ORDER BY at",
            (mode, start, end))]
