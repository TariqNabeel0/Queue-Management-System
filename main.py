import asyncio
import csv
import io
import logging
import re
from os import environ
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import replace
from hmac import compare_digest
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Body, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from httpx import AsyncClient
from pydantic import BaseModel

from queue_config import QueueSettings
from queue_scheduler import USERS, Scheduler, Simulator
from ravan_provider import BASE_URL, RavanProvider, validate_live_settings
from analytics_store import AnalyticsStore
from dashboard_api import DashboardRuntime, router as dashboard_router
from ravan_analytics import RavanAnalytics, normalize_session

logger = logging.getLogger(__name__)
PHONE_PATTERN = re.compile(r"\+?[0-9]+")
COUNTRY_CODE = "91"
INVALID_PHONE = "Phone must contain only digits, with an optional leading +."
calls = []
campaigns = []


def normalize_phone(raw):
    phone = raw.strip()
    if not PHONE_PATTERN.fullmatch(phone):
        return None
    if phone.startswith("+"):
        return phone
    if len(phone) == 10:
        return "+" + COUNTRY_CODE + phone
    if len(phone) == 11 and phone.startswith("0"):
        return "+" + COUNTRY_CODE + phone[1:]
    if len(phone) == 12 and phone.startswith(COUNTRY_CODE):
        return "+" + phone
    return phone


@asynccontextmanager
async def lifespan(application: FastAPI):
    if getattr(application.state, "queue_lifespan_active", False):
        raise RuntimeError("A scheduler is already running for this application")
    application.state.queue_lifespan_active = True
    try:
        settings = QueueSettings.from_env()
        async with AsyncExitStack() as resources:
            if settings.mode == "live":
                validate_live_settings(settings)
            store = AnalyticsStore(environ.get("DASHBOARD_DB_PATH", str(Path(__file__).parent / "data" / "analytics.sqlite3")))
            resources.callback(store.close)
            store.interrupt_previous()
            application.state.analytics = store
            service = None
            if settings.mode == "live":
                client = await resources.enter_async_context(AsyncClient(
                    base_url=BASE_URL, headers={"X-Api-Key": settings.ravan_api_key},
                    timeout=settings.request_timeout, follow_redirects=False,
                ))
                service = RavanAnalytics(client, store, settings)
                def on_detail(call_id, data, source):
                    normalized = normalize_session(data)
                    if normalized:
                        store.provider_detail(call_id, normalized, source)
                handler = RavanProvider(
                    settings, client, on_session=lambda call_id, session: store.update(
                        call_id, {"provider_session_id": session, "provider_status": "acknowledged"}),
                    on_detail=on_detail, on_event=store.api_event,
                )
            else:
                handler = Simulator(settings)
            scheduler = Scheduler(calls, settings, handler, on_change=store.lifecycle)
            application.state.scheduler = scheduler
            runtime = DashboardRuntime(scheduler, store, service)
            application.state.dashboard = runtime
            task = asyncio.create_task(scheduler.run(), name="queue-scheduler")
            monitoring = asyncio.create_task(runtime.run(), name="dashboard-analytics")
            try:
                yield
            finally:
                monitoring.cancel()
                with suppress(asyncio.CancelledError):
                    await monitoring
                await runtime.close()
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
    finally:
        application.state.scheduler = None
        application.state.analytics = None
        application.state.dashboard = None
        application.state.queue_lifespan_active = False


app = FastAPI(title="Voice Call Queue", lifespan=lifespan)
app.include_router(dashboard_router)
app.mount("/dashboard-assets", StaticFiles(directory=Path(__file__).parent / "frontend" / "dashboard"), name="dashboard-assets")


@app.middleware("http")
async def local_application_only(request: Request, call_next):
    if request.url.path != "/webhooks/ravan":
        client = request.client.host if request.client else ""
        if client not in {"127.0.0.1", "::1"} or request.headers.get("x-forwarded-host") or request.headers.get("forwarded"):
            return JSONResponse(status_code=403, content={"detail": "Local application access only."})
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
            return JSONResponse(status_code=403, content={"detail": "Cross-origin access denied."})
    return await call_next(request)


class CallRequest(BaseModel):
    user_id: str
    phone: str


class CampaignRequest(BaseModel):
    name: str
    user_id: str
    phones: list[str]


class Limits(BaseModel):
    concurrency: int
    cps: dict[str, int]


RavanTerminalStatus = Literal["completed", "failed", "busy", "no_answer", "voicemail"]
RAVAN_WEBHOOK_PATH = "/webhooks/ravan"


class RavanCompletionData(BaseModel):
    call_session_id: UUID
    status: RavanTerminalStatus


class RavanCompletion(BaseModel):
    event: Literal["call.completed"]
    org_id: UUID
    data: RavanCompletionData
    call_session_id: UUID | None = None


class RavanLiveCallSession(BaseModel):
    id: UUID
    organization_id: UUID
    status: RavanTerminalStatus


class RavanLiveCompletion(BaseModel):
    event: Literal["call_completed"]
    call_session: RavanLiveCallSession
    call_session_id: UUID | None = None

    def normalize(self) -> RavanCompletion:
        session = self.call_session
        return RavanCompletion(
            event="call.completed",
            org_id=session.organization_id,
            data=RavanCompletionData(call_session_id=session.id, status=session.status),
            call_session_id=self.call_session_id,
        )


@app.exception_handler(RequestValidationError)
async def redact_webhook_validation_error(request: Request, error: RequestValidationError):
    if request.method != "POST" or request.url.path != RAVAN_WEBHOOK_PATH:
        return await request_validation_exception_handler(request, error)
    if (store := getattr(app.state, "analytics", None)) is not None:
        store.webhook(None, "rejected")
    # FastAPI's default validation response can echo the original payload.
    return JSONResponse(status_code=422, content={
        "detail": [{"loc": item["loc"], "type": item["type"]} for item in error.errors()],
    })


@app.post(RAVAN_WEBHOOK_PATH)
async def ravan_webhook(
    payload: Annotated[RavanCompletion | RavanLiveCompletion, Body(discriminator="event")],
    x_ravan_webhook_token: str = Header(default=""),
):
    store = getattr(app.state, "analytics", None)
    def reject(status, detail):
        if store is not None:
            store.webhook(None, "rejected")
        raise HTTPException(status_code=status, detail=detail)
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler is None or not isinstance(scheduler.handler, RavanProvider):
        reject(503, "Ravan integration is unavailable.")
    provider = scheduler.handler
    token = provider.settings.ravan_webhook_token
    if token and not compare_digest(token.encode(), x_ravan_webhook_token.encode()):
        reject(401, "Invalid webhook token.")
    completion = payload.normalize() if isinstance(payload, RavanLiveCompletion) else payload
    session_id = completion.data.call_session_id
    if completion.call_session_id is not None and completion.call_session_id != session_id:
        reject(422, "Conflicting webhook session IDs.")
    if provider.settings.ravan_org_id is not None and completion.org_id != provider.settings.ravan_org_id:
        reject(403, "Unexpected webhook organization.")
    if store is not None:
        store.webhook(str(session_id), "validated")
    provider.notify_completion(str(session_id))
    logger.info("ravan_completion_hint_received event=%s", payload.event)
    return {"received": True}


def add_call(user_id, phone):
    scheduler = getattr(app.state, "scheduler", None)
    store = getattr(app.state, "analytics", None)
    call_id = (store.submit(user_id, phone, scheduler.settings.mode, scheduler.settings.ravan_agent_id
                            if scheduler.settings.mode == "live" else "simulator")
               if store is not None and scheduler is not None else len(calls) + 1)
    call = {
        "id": call_id,
        "user_id": user_id,
        "phone": phone,
        "status": "queued",
        "started_at": None,
        "ended_at": None,
    }
    calls.append(call)
    logger.info("call_queued call_id=%s user_id=%s", call["id"], user_id)
    if scheduler is not None:
        scheduler.notify()
    return call


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(Path(__file__).parent / "frontend" / "index.html")


@app.post("/calls")
async def create_call(request: CallRequest):
    if request.user_id not in USERS:
        raise HTTPException(status_code=400, detail="Unknown user. Use A, B or C.")
    phone = normalize_phone(request.phone)
    if phone is None:
        raise HTTPException(status_code=400, detail=INVALID_PHONE)
    return add_call(request.user_id, phone)


@app.post("/calls/upload")
async def upload_calls(user_id: str = Form(...), file: UploadFile = File(...)):
    if user_id not in USERS:
        raise HTTPException(status_code=400, detail="Unknown user. Use A, B or C.")
    try:
        text = (await file.read()).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be a UTF-8 CSV.")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "phone" not in reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV must have a phone column.")

    valid_phones = []
    skipped = 0
    for row in reader:
        phone = normalize_phone(row["phone"] or "")
        if phone:
            valid_phones.append(phone)
        else:
            skipped += 1

    if not valid_phones:
        raise HTTPException(status_code=400, detail="CSV has no valid phone numbers.")

    for phone in valid_phones:
        add_call(user_id, phone)
    return {"accepted": len(valid_phones), "skipped": skipped}


@app.get("/calls")
async def list_calls():
    return calls


def current_limits():
    settings = app.state.scheduler.settings
    return {"concurrency": settings.concurrency, "cps": dict(zip(USERS, settings.cps))}


@app.get("/settings")
async def get_settings():
    return current_limits()


@app.put("/settings")
async def update_settings(limits: Limits):
    if set(limits.cps) != set(USERS):
        raise HTTPException(status_code=400, detail="Set CPS for users A, B and C.")
    scheduler = app.state.scheduler
    try:
        scheduler.settings = replace(scheduler.settings, concurrency=limits.concurrency,
                                     cps=tuple(limits.cps[user] for user in USERS))
    except ValueError:
        raise HTTPException(status_code=400, detail="Limits must be whole numbers of 0 or more.")
    scheduler.notify()
    return current_limits()


@app.post("/campaigns")
async def create_campaign(request: CampaignRequest):
    if request.user_id not in USERS:
        raise HTTPException(status_code=400, detail="Unknown user. Use A, B or C.")
    name = request.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Enter a campaign name.")
    if not request.phones:
        raise HTTPException(status_code=400, detail="Select at least one number.")
    phones = []
    for raw in request.phones:
        phone = normalize_phone(raw)
        if phone is None:
            raise HTTPException(status_code=400, detail=f"Invalid number: {raw.strip()}. {INVALID_PHONE}")
        phones.append(phone)
    campaign = {
        "id": len(campaigns) + 1,
        "name": name,
        "user_id": request.user_id,
        "phones": phones,
        "status": "draft",
        "call_ids": [],
    }
    campaigns.append(campaign)
    return campaign


@app.get("/campaigns")
async def list_campaigns():
    return campaigns


@app.post("/campaigns/{campaign_id}/call")
async def call_campaign(campaign_id: int):
    campaign = next((item for item in campaigns if item["id"] == campaign_id), None)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    if campaign["status"] != "draft":
        raise HTTPException(status_code=400, detail="This campaign has already been called.")
    for phone in campaign["phones"]:
        call = add_call(campaign["user_id"], phone)
        campaign["call_ids"].append(call["id"])
    campaign["status"] = "called"
    return campaign
