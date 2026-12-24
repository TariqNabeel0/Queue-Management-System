import asyncio
import csv
import hmac
import io
import logging
import re
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from httpx import AsyncClient
from pydantic import BaseModel

from queue_config import QueueSettings
from queue_scheduler import USERS, Scheduler, Simulator
from ravan_provider import BASE_URL, RavanProvider, validate_live_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)
SESSION_KEYS = ("call_session_id", "callSessionId", "session_id", "sessionId")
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
                client = await resources.enter_async_context(AsyncClient(
                    base_url=BASE_URL, headers={"X-Api-Key": settings.ravan_api_key},
                    timeout=settings.request_timeout, follow_redirects=False,
                ))
                handler = RavanProvider(settings, client)
                application.state.provider = handler
            else:
                handler = Simulator(settings)
            scheduler = Scheduler(calls, settings, handler)
            application.state.scheduler = scheduler
            task = asyncio.create_task(scheduler.run(), name="queue-scheduler")
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
    finally:
        application.state.scheduler = None
        application.state.provider = None
        application.state.queue_lifespan_active = False


app = FastAPI(title="Voice Call Queue", lifespan=lifespan)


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


def add_call(user_id, phone):
    call = {
        "id": len(calls) + 1,
        "user_id": user_id,
        "phone": phone,
        "status": "queued",
        "started_at": None,
        "ended_at": None,
    }
    calls.append(call)
    logger.info("call_queued call_id=%s user_id=%s", call["id"], user_id)
    scheduler = getattr(app.state, "scheduler", None)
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


@app.post("/webhooks/ravan")
async def ravan_webhook(payload: dict, token: str = ""):
    provider = getattr(app.state, "provider", None)
    if provider is None:
        return {"received": True, "updated": False}
    expected = provider.settings.ravan_webhook_token
    if expected and not hmac.compare_digest(token.encode(), expected.encode()):
        logger.warning("ravan_webhook rejected reason=invalid_token")
        raise HTTPException(status_code=401, detail="Invalid webhook token.")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    session_id = next((data[key] for key in SESSION_KEYS if data.get(key)), None)
    result = provider.deliver(session_id, data.get("status"))
    logger.info("ravan_webhook event=%s session=%s status=%s result=%s fields=%s",
                payload.get("event"), session_id, data.get("status"), result, sorted(data))
    return {"received": True, "updated": result == "updated"}
