"""Local operator dashboard endpoints and background analytics refresh."""

import asyncio
import csv
import io
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from os import environ
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response

from analytics_store import mask_phone, seconds_between, timestamp
from queue_scheduler import USERS
from ravan_analytics import ProviderReadError

router = APIRouter()
TERMINAL = {"completed", "failed"}
Mode = Literal["simulation", "live"]


class DashboardRuntime:
    def __init__(self, scheduler, store, provider):
        self.scheduler = scheduler
        self.store = store
        self.provider = provider
        self.low_credit = Decimal(environ.get("DASHBOARD_LOW_CREDIT_THRESHOLD", "100"))
        if not self.low_credit.is_finite() or self.low_credit < 0:
            raise ValueError("DASHBOARD_LOW_CREDIT_THRESHOLD must be non-negative")
        self.sensitive = environ.get("DASHBOARD_ALLOW_SENSITIVE_DETAILS", "false").lower() == "true"
        self.refresh_task = None
        self.sync_task = None

    def refresh(self):
        if self.provider and (self.refresh_task is None or self.refresh_task.done()):
            self.refresh_task = asyncio.create_task(self.provider.refresh_profile())

    async def run(self):
        while True:
            snap = self.scheduler.snapshot()
            self.store.utilization(self.scheduler.settings.mode, snap["occupied"], snap["capacity"])
            await asyncio.sleep(10)
            self.refresh()
            if self.provider and (self.sync_task is None or self.sync_task.done()):
                self.sync_task = asyncio.create_task(self.provider.reconcile())

    async def close(self):
        tasks = [task for task in (self.refresh_task, self.sync_task) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def profile(self):
        if not self.provider:
            return {"state": "simulation", "data": None, "updated_at": None, "error": None}
        self.refresh()
        return self.provider.profile_snapshot()


def local_runtime(request: Request):
    # Account authentication has not been implemented. Only a trusted local operator
    # can access global analytics; the public webhook gateway has no dashboard routes.
    if request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise HTTPException(403, "Dashboard is available on localhost only.")
    runtime = getattr(request.app.state, "dashboard", None)
    if runtime is None:
        raise HTTPException(503, "Dashboard is starting.")
    return runtime


def bounds(start: date | None = None, end: date | None = None):
    today = datetime.now(UTC).date()
    start = start or today - timedelta(days=6)
    end = end or today
    if end < start or (end - start).days > 3660 or end == date.max:
        raise HTTPException(422, "Choose a valid date range of up to 3661 days.")
    return start.isoformat(), (end + timedelta(days=1)).isoformat()


def day_key(row, field):
    value = row.get(field)
    return value[:10] if value else ""


def within(rows, limits, field="queued_at"):
    return [row for row in rows if limits[0] <= day_key(row, field) < limits[1]]


def credit_rows(rows):
    return [row for row in rows if row["mode"] == "live" and row["status"] in TERMINAL
            and row["provider_session_id"] and row["provider_status"] in {"completed", "failed", "busy", "no_answer", "voicemail"}]


def credit_date_rows(rows, limits):
    return within(credit_rows(rows), limits, "provider_ended_at")


def sum_decimal(rows, key):
    values = [Decimal(row[key]) for row in rows if row.get(key) is not None]
    return str(sum(values, Decimal(0))) if values else None


def average(values):
    known = [value for value in values if value is not None]
    return round(sum(known) / len(known), 2) if known else None


def metrics(rows, billed=None):
    counts = Counter(row["status"] for row in rows)
    terminal = counts["completed"] + counts["failed"]
    durations = [row["duration_sec"] for row in rows if row["duration_sec"] is not None]
    billed = credit_rows(rows) if billed is None else billed
    return {
        "submitted": len(rows), "completed": counts["completed"], "failed": counts["failed"],
        "interrupted": counts["interrupted"],
        "success_rate": round(counts["completed"] / terminal * 100, 2) if terminal else None,
        "conversation_minutes": round(sum(durations) / 60, 2) if durations else None,
        "average_duration_sec": average(durations),
        "average_wait_sec": average([row["queue_wait_sec"] for row in rows]),
        "average_latency_ms": average([row["latency_ms"] for row in rows]),
        "credits": sum_decimal(billed, "total_credits"),
        "billed_calls": sum(row["total_credits"] is not None for row in billed),
        "pending_billing": sum(row["mode"] == "live" and row["total_credits"] is None
                               and (bool(row["provider_session_id"]) or row["status"] in {"active", "interrupted"})
                               for row in rows),
    }


def selected_mode(runtime, mode):
    return mode or runtime.scheduler.settings.mode


def billing_groups(rows, field):
    groups = defaultdict(list)
    for row in rows:
        groups[row.get(field) or "Unassigned"].append(row)
    return [{"id": key, "credits": sum_decimal(items, "total_credits"), "calls": len(items)}
            for key, items in sorted(groups.items())]


def live_data(runtime):
    snap = runtime.scheduler.snapshot()
    now = timestamp()
    for group in ("active", "queued"):
        enriched = []
        for call in snap[group]:
            row = runtime.store.get(call["id"]) or {}
            enriched.append({
                **row, "id": call["id"], "user_id": call["user_id"],
                "phone": mask_phone(call["phone"]), "status": call["status"],
                "slot_reserved": call["status"] == "active",
                "provider_connected": bool(row.get("provider_started_at") and not row.get("provider_ended_at")),
                "elapsed_sec": seconds_between(row.get("provider_started_at") or call["started_at"], now),
                "waiting_sec": seconds_between(row.get("queued_at"), now) if group == "queued" else row.get("queue_wait_sec"),
            })
        snap[group] = enriched
    snap.update(mode=runtime.scheduler.settings.mode, updated_at=now)
    return snap


@router.get("/dashboard", include_in_schema=False)
def dashboard_page(runtime=Depends(local_runtime)):
    return FileResponse(Path(__file__).parent / "frontend" / "dashboard" / "index.html")


@router.get("/api/dashboard/live")
async def live(runtime=Depends(local_runtime)):
    return live_data(runtime)


@router.get("/api/dashboard/overview")
async def overview(start: date | None = None, end: date | None = None, mode: Mode | None = None,
                   runtime=Depends(local_runtime)):
    limits = bounds(start, end)
    mode = selected_mode(runtime, mode)
    rows = runtime.store.rows(mode)
    today = datetime.now(UTC).date()
    counts = metrics(within(rows, limits), credit_date_rows(rows, limits))
    counts["credits_today"] = sum_decimal(credit_date_rows(rows, bounds(today, today)), "total_credits")
    snap = live_data(runtime)
    return {"metrics": counts, "live": {key: snap[key] for key in ("occupied", "capacity", "available", "running", "mode")},
            "queued": len(snap["queued"]), "organization": runtime.profile(), "mode": mode,
            "updated_at": timestamp()}


@router.get("/api/dashboard/credits")
async def credits(start: date | None = None, end: date | None = None, runtime=Depends(local_runtime)):
    profile = runtime.profile()
    balance = (profile["data"] or {}).get("total_credits")
    rows = runtime.store.rows("live")
    all_billed = credit_rows(rows)
    today = datetime.now(UTC).date()
    selected = credit_date_rows(rows, bounds(start, end))
    known = [row for row in selected if row["total_credits"] is not None]
    total = sum_decimal(known, "total_credits")
    duration_known = [row for row in known if row["duration_sec"] is not None]
    minutes = sum(Decimal(str(row["duration_sec"])) for row in duration_known) / 60
    minute_credits = sum_decimal(duration_known, "total_credits")
    return {
        "organization": profile, "low_credit_threshold": str(runtime.low_credit),
        "low_credit": Decimal(balance) < runtime.low_credit if balance is not None else None,
        "application_total": sum_decimal(all_billed, "total_credits"), "selected_total": total,
        "today": sum_decimal(credit_date_rows(rows, bounds(today, today)), "total_credits"),
        "week": sum_decimal(credit_date_rows(rows, bounds(today - timedelta(days=today.weekday()), today)), "total_credits"),
        "month": sum_decimal(credit_date_rows(rows, bounds(today.replace(day=1), today)), "total_credits"),
        "model_credits": sum_decimal(selected, "model_credits"), "provider_credits": sum_decimal(selected, "provider_credits"),
        "average_per_call": str(Decimal(total) / len(known)) if known else None,
        "average_per_minute": str(Decimal(minute_credits) / minutes) if minutes and minute_credits is not None else None,
        "pending_billing": metrics(rows)["pending_billing"], "billed_calls": len(known),
        "users": billing_groups(selected, "user_id"), "agents": billing_groups(selected, "agent_id"),
        "highest_calls": sorted(known, key=lambda row: Decimal(row["total_credits"]), reverse=True)[:10],
        "updated_at": timestamp(),
    }


class HistoryFilters:
    def __init__(self, start: date | None = None, end: date | None = None, mode: Mode | None = None,
                 search: str = "", user: str = "", agent: str = "", status: str = "",
                 sort: Literal["queued_at", "provider_started_at", "duration_sec", "total_credits", "id", "status"] = "queued_at",
                 order: Literal["asc", "desc"] = "desc"):
        self.limits = bounds(start, end)
        self.mode, self.search, self.user, self.agent, self.status = mode, search.casefold(), user, agent, status
        self.sort, self.order = sort, order

    def apply(self, runtime):
        rows = within(runtime.store.rows(selected_mode(runtime, self.mode)), self.limits)
        rows = [row for row in rows if
                (not self.user or row["user_id"] == self.user)
                and (not self.agent or self.agent in {row["agent_id"], row["agent_name"]})
                and (not self.status or self.status in {row["status"], row["provider_status"]})
                and (not self.search or any(self.search in str(row.get(key) or "").casefold()
                     for key in ("id", "provider_session_id", "phone", "agent_name", "agent_id", "user_id")))]
        def sort_value(row):
            value = row[self.sort]
            return Decimal(value) if self.sort == "total_credits" else value
        known = sorted((row for row in rows if row[self.sort] is not None),
                       key=sort_value, reverse=self.order == "desc")
        return known + [row for row in rows if row[self.sort] is None]


@router.get("/api/dashboard/calls")
async def history(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                  filters: HistoryFilters = Depends(), runtime=Depends(local_runtime)):
    rows = filters.apply(runtime)
    return {"items": rows[(page - 1) * page_size:page * page_size], "total": len(rows),
            "page": page, "page_size": page_size, "updated_at": timestamp()}


def csv_safe(value):
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


@router.get("/api/dashboard/calls/export")
async def export(filters: HistoryFilters = Depends(), runtime=Depends(local_runtime)):
    rows = filters.apply(runtime)
    columns = ["id", "user_id", "agent_id", "agent_name", "phone", "status", "provider_status",
               "duration_sec", "total_credits", "provider_started_at", "queued_at", "mode"]
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(columns)
    writer.writerows([csv_safe(row.get(column)) for column in columns] for row in rows)
    return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=calls.csv"})


@router.get("/api/dashboard/calls/{call_id}")
async def call_detail(call_id: int, runtime=Depends(local_runtime)):
    row = runtime.store.get(call_id)
    if row is None:
        raise HTTPException(404, "Call not found.")
    result = {"call": row, "sensitive_state": "disabled", "conversation": None}
    if runtime.sensitive and runtime.provider and row["provider_session_id"]:
        try:
            _, data = await runtime.provider.detail(row["provider_session_id"], row["organization_id"])
            url = data.get("recording_url")
            result["conversation"] = {
                "recording_url": url if isinstance(url, str) and url.startswith("https://") else None,
                "transcripts": data.get("transcripts"),
                "analysis": data.get("post_call_analysis_result"),
                "summary": data.get("summary"),
            }
            result["sensitive_state"] = "available"
        except ProviderReadError:
            result["sensitive_state"] = "unavailable"
    return result


@router.get("/api/dashboard/analytics")
async def analytics(start: date | None = None, end: date | None = None, mode: Mode | None = None,
                    runtime=Depends(local_runtime)):
    limits = bounds(start, end)
    mode = selected_mode(runtime, mode)
    all_rows = runtime.store.rows(mode)
    rows = within(all_rows, limits)
    billed = credit_date_rows(all_rows, limits)
    by_day = defaultdict(list)
    credits_by_day = defaultdict(list)
    for row in rows:
        by_day[day_key(row, "queued_at")].append(row)
    for row in billed:
        credits_by_day[day_key(row, "provider_ended_at")].append(row)
    samples = runtime.store.utilization_rows(mode, *limits)
    sample_days = defaultdict(list)
    for sample in samples:
        if sample["capacity"]:
            sample_days[sample["at"][:10]].append(sample["occupied"] / sample["capacity"] * 100)
    series = []
    current = date.fromisoformat(limits[0])
    while current.isoformat() < limits[1]:
        day = current.isoformat()
        series.append({"date": day, "calls": len(by_day[day]),
                       "credits": sum_decimal(credits_by_day[day], "total_credits"),
                       "average_duration": average([row["duration_sec"] for row in by_day[day]]),
                       "utilization_percent": average(sample_days[day])})
        current += timedelta(days=1)
    hours = Counter(int(row["dispatched_at"][11:13]) for row in rows if row["dispatched_at"])
    return {"series": series, "outcomes": dict(Counter(row["status"] for row in rows)),
            "users": dict(Counter(row["user_id"] for row in rows)),
            "agent_credits": billing_groups(billed, "agent_id"),
            "peak_hours": [{"hour": hour, "calls": hours[hour]} for hour in range(24)],
            "updated_at": timestamp()}


@router.get("/api/dashboard/users")
async def users(start: date | None = None, end: date | None = None, mode: Mode | None = None,
                runtime=Depends(local_runtime)):
    rows = runtime.store.rows(selected_mode(runtime, mode))
    limits = bounds(start, end)
    snap = live_data(runtime)
    return {"items": [{"user_id": user, **metrics(
        within([row for row in rows if row["user_id"] == user], limits),
        credit_date_rows([row for row in rows if row["user_id"] == user], limits)),
        "active": sum(row["user_id"] == user for row in snap["active"]),
        "queued": sum(row["user_id"] == user for row in snap["queued"]),
        "cps_limit": snap["cps"][user]["limit"]} for user in USERS], "live_mode": snap["mode"]}


@router.get("/api/dashboard/agents")
async def agents(start: date | None = None, end: date | None = None, mode: Mode | None = None,
                 runtime=Depends(local_runtime)):
    rows = runtime.store.rows(selected_mode(runtime, mode))
    limits = bounds(start, end)
    groups = defaultdict(list)
    for row in rows:
        groups[row["agent_id"] or "Unassigned"].append(row)
    return {"items": [{"agent_id": key, "agent_name": next((row["agent_name"] for row in items if row["agent_name"]), key),
                       **metrics(within(items, limits), credit_date_rows(items, limits))}
                      for key, items in groups.items()]}


@router.get("/api/dashboard/webhooks")
async def webhooks(runtime=Depends(local_runtime)):
    return runtime.store.webhook_stats()


@router.get("/api/dashboard/health")
async def health(runtime=Depends(local_runtime)):
    snap = runtime.scheduler.snapshot()
    provider = runtime.store.provider_health()
    return {"mode": runtime.scheduler.settings.mode, "running": snap["running"],
            "heartbeat": snap["heartbeat"], "unverified_active": snap["unverified"],
            "interrupted": [row["id"] for row in runtime.store.rows("live") if row["status"] == "interrupted"],
            "provider": provider, "organization": runtime.profile(), "updated_at": timestamp()}


@router.get("/api/dashboard/organization-sessions")
async def organization_sessions(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                                runtime=Depends(local_runtime)):
    provider = runtime.provider
    rows = runtime.store.organization_rows(provider.org_id) if provider and provider.org_id else []
    rows.sort(key=lambda row: row.get("provider_started_at") or "", reverse=True)
    return {"items": rows[(page - 1) * page_size:page * page_size], "total": len(rows),
            "sync": provider.sync_status if provider else {"state": "simulation"}}


@router.post("/api/dashboard/organization-sessions/sync", status_code=202)
async def sync_sessions(start: date | None = None, end: date | None = None,
                        agent_id: str | None = None, status: str | None = None,
                        sort_by: str | None = None, sort_order: Literal["asc", "desc"] = "desc",
                        runtime=Depends(local_runtime)):
    if not runtime.provider or not runtime.provider.org_id:
        raise HTTPException(409, "Configure live mode and RAVAN_ORG_ID to synchronize organization calls.")
    if runtime.sync_task and not runtime.sync_task.done():
        raise HTTPException(409, "A provider synchronization is already running.")
    limits = bounds(start, end)
    filters = {"started_after": limits[0] + "T00:00:00Z", "started_before": limits[1] + "T00:00:00Z",
               "sort_order": sort_order}
    filters.update({key: value for key, value in {"agent_id": agent_id, "status": status, "sort_by": sort_by}.items() if value})
    runtime.sync_task = asyncio.create_task(runtime.provider.sync_history(filters))
    return {"state": "scheduled"}
