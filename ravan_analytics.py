"""Read-only Ravan organization analytics and verified session reconciliation."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic

import httpx

from analytics_store import decimal_text, mask_phone, timestamp
from ravan_provider import DETAIL_PATH, TERMINAL, response_object, session_uuid

PROFILE_PATH = "/api/v1/organizations/profile"
LIST_PATH = "/api/v1/calling/call-sessions"
PROFILE_FIELDS = ("id", "name", "total_credits", "max_credits", "plan_name", "sub_status",
                  "period_end", "max_concurrency", "max_agents", "can_use_api", "api_rate_limit",
                  "extra_credit_price", "can_record_calls")
LATENCY_WINDOW = timedelta(hours=1)


def iso_timestamp(value):
    try:
        date = datetime.fromisoformat(value)
        if date.tzinfo is not None:
            return date.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (ValueError, TypeError):
        pass
    return None


def normalize_session(data, *, listing=False):
    if not isinstance(data, dict) or not session_uuid(data.get("id")):
        return None
    fields = {
        "agent_id": "agentId", "agent_name": "agentName", "organization_id": "organizationId",
        "provider_started_at": "startedAt", "provider_ended_at": "endedAt",
        "duration_sec": "durationSec", "reported_cost": "costTotal",
        "disconnect_reason": "disconnectReason", "latency_ms": "callLatencyMs",
    }
    snake = {"provider_started_at": "started_at", "provider_ended_at": "ended_at",
             "reported_cost": "cost_total", "latency_ms": "call_latency_ms"}
    normalized = {key: data.get(camel if listing else snake.get(key, key)) for key, camel in fields.items()}
    normalized["provider_session_id"] = session_uuid(data["id"])
    normalized["organization_id"] = session_uuid(normalized["organization_id"])
    normalized["provider_status"] = data.get("status")
    normalized["last_sync_at"] = timestamp()
    for key in ("provider_started_at", "provider_ended_at"):
        normalized[key] = iso_timestamp(normalized[key])
    for key in ("duration_sec", "latency_ms"):
        value = decimal_text(normalized[key])
        normalized[key] = float(value) if value is not None else None
    breakdown = data.get("creditBreakdown" if listing else "credit_breakdown")
    if not isinstance(breakdown, dict):
        breakdown = {}
    for key in ("total_credits", "model_credits", "provider_credits"):
        normalized[key] = decimal_text(breakdown.get(key)) if normalized["provider_status"] in TERMINAL else None
    normalized["reported_cost"] = decimal_text(normalized["reported_cost"]) if normalized["provider_status"] in TERMINAL else None
    if listing:
        normalized["phone"] = mask_phone(data.get("calleeNumber"))
    return normalized


class ProviderReadError(Exception):
    pass


class RavanAnalytics:
    def __init__(self, client, store, settings, *, ttl=60):
        self.client = client
        self.store = store
        self.settings = settings
        self.org_id = str(settings.ravan_org_id) if settings.ravan_org_id else None
        self.ttl = ttl
        self.profile = None
        self.profile_updated = None
        self.profile_attempt = -float("inf")
        self.profile_error = None
        self.profile_lock = asyncio.Lock()
        self.sync_lock = asyncio.Lock()
        self.sync_status = {"state": "idle", "updated_at": None, "count": 0}
        self.reconcile_attempts = {}
        self.latency_attempt = -float("inf")

    async def read(self, path, operation, params=None):
        error = "unavailable"
        for attempt in range(2):
            try:
                async with asyncio.timeout(self.settings.request_timeout):
                    response = await self.client.get(path, params=params)
                if response.is_success:
                    body = response_object(response)
                    if body is not None:
                        return body
                    error = "invalid_response"
                else:
                    error = f"http_{response.status_code}"
                    # Rate-limit responses are retried on the next scheduled refresh.
                    if response.status_code < 500:
                        break
            except (httpx.RequestError, TimeoutError):
                error = "timeout_or_connection"
            if attempt == 0:
                await asyncio.sleep(0.25)
        self.store.api_event(operation, error)
        raise ProviderReadError(error)

    async def refresh_profile(self):
        if not self.org_id:
            return
        async with self.profile_lock:
            if monotonic() - self.profile_attempt < self.ttl:
                return
            self.profile_attempt = monotonic()
            try:
                body = await self.read(f"{PROFILE_PATH}/{self.org_id}", "profile")
                if session_uuid(body.get("id")) != self.org_id:
                    self.store.api_event("profile", "organization_mismatch")
                    raise ProviderReadError("organization_mismatch")
                self.profile = {key: body.get(key) for key in PROFILE_FIELDS}
                for key in ("total_credits", "max_credits", "extra_credit_price"):
                    self.profile[key] = decimal_text(self.profile[key])
                self.profile_updated = timestamp()
                self.profile_error = None
                self.store.api_event("profile", "ok")
            except ProviderReadError as error:
                self.profile_error = str(error)

    def profile_snapshot(self):
        state = "configuration_required" if not self.org_id else "pending"
        if self.profile_error:
            state = "stale" if self.profile is not None else "unavailable"
        elif self.profile is not None:
            age = (datetime.now(UTC) - datetime.fromisoformat(self.profile_updated)).total_seconds()
            state = "stale" if age > self.ttl * 2 else "fresh"
        return {"state": state, "data": self.profile, "updated_at": self.profile_updated,
                "error": self.profile_error}

    async def detail(self, session_id, expected_org=None):
        if not session_uuid(session_id):
            raise ProviderReadError("invalid_session")
        body = await self.read(f"{DETAIL_PATH}/{session_id}", "detail")
        data = body.get("data") if body.get("success") is True else None
        record = normalize_session(data)
        org = expected_org or self.org_id
        if not record or record["provider_session_id"] != session_id or (org and record["organization_id"] != org):
            self.store.api_event("detail", "identity_mismatch")
            raise ProviderReadError("identity_mismatch")
        self.store.api_event("detail", "ok")
        return record, data

    async def sync_history(self, filters=None, *, max_pages=100, page_size=20):
        if not self.org_id:
            self.sync_status = {"state": "configuration_required", "updated_at": timestamp(), "count": 0}
            return self.sync_status
        async with self.sync_lock:
            seen = set()
            self.sync_status = {"state": "running", "updated_at": timestamp(), "count": 0}
            try:
                complete = False
                for page in range(1, max_pages + 1):
                    params = {**(filters or {}), "page": page, "page_size": page_size}
                    body = await self.read(LIST_PATH, "list_sessions", params)
                    data = body.get("data") if body.get("success") is True else None
                    items = data.get("callSessions") if isinstance(data, dict) else None
                    if not isinstance(items, list):
                        raise ProviderReadError("invalid_list_response")
                    new = 0
                    for item in items:
                        row = normalize_session(item, listing=True)
                        if not row or row["organization_id"] != self.org_id:
                            raise ProviderReadError("identity_mismatch")
                        session = row["provider_session_id"]
                        if session not in seen:
                            self.store.organization_upsert(row)
                            seen.add(session)
                            new += 1
                    self.sync_status["count"] = len(seen)
                    if len(items) < page_size:
                        complete = True
                        break
                    if not new:
                        break
                self.sync_status["state"] = "complete" if complete else "partial"
                self.store.api_event("list_sessions", "ok")
            except ProviderReadError as error:
                self.sync_status.update(state="unavailable", error=str(error))
                self.store.api_event("list_sessions", str(error))
            self.sync_status["updated_at"] = timestamp()
            return dict(self.sync_status)

    async def reconcile(self):
        candidates = [row for row in self.store.rows("live")
                      if row["provider_session_id"] and row["status"] in ("completed", "failed", "interrupted")
                      and (row["total_credits"] is None or row["status"] == "interrupted")]
        candidates.sort(key=lambda row: self.reconcile_attempts.get(row["id"], -float("inf")))
        for row in candidates[:10]:
            if monotonic() - self.reconcile_attempts.get(row["id"], -float("inf")) < self.ttl:
                continue
            self.reconcile_attempts[row["id"]] = monotonic()
            try:
                record, _ = await self.detail(row["provider_session_id"], row["organization_id"])
            except ProviderReadError:
                continue
            self.store.provider_detail(row["id"], record)
            if row["status"] == "interrupted" and record["provider_status"] in TERMINAL:
                self.store.update(row["id"], {
                    "status": "completed" if TERMINAL[record["provider_status"]] else "failed",
                    "completion_source": "reconciliation",
                })
        await self.sync_latency()

    async def sync_latency(self):
        # callLatencyMs is documented only on List Call Sessions, not on session detail,
        # so recently finished calls without latency are matched from a short listing window.
        if not self.org_id or monotonic() - self.latency_attempt < self.ttl:
            return
        cutoff = (datetime.now(UTC) - LATENCY_WINDOW).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        pending = [row for row in self.store.rows("live")
                   if row["provider_session_id"] and row["status"] in ("completed", "failed")
                   and row["latency_ms"] is None and row["dispatched_at"] and (row["ended_at"] or "") >= cutoff]
        if not pending:
            return
        self.latency_attempt = monotonic()
        earliest = min(datetime.fromisoformat(row["dispatched_at"]) for row in pending) - timedelta(minutes=1)
        await self.sync_history({"started_after": earliest.isoformat(timespec="seconds").replace("+00:00", "Z"),
                                 "sort_order": "desc"})
        latency = {row["provider_session_id"]: row.get("latency_ms") for row in self.store.organization_rows(self.org_id)}
        for row in pending:
            if latency.get(row["provider_session_id"]) is not None:
                self.store.update(row["id"], {"latency_ms": latency[row["provider_session_id"]]})
