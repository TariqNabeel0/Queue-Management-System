import asyncio
import csv
import io
import logging
import re
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from httpx import AsyncClient
from pydantic import BaseModel

from queue_config import QueueSettings
from queue_scheduler import USERS, Scheduler, Simulator
from ravan_provider import BASE_URL, RavanProvider, validate_live_settings

logger = logging.getLogger(__name__)
PHONE_PATTERN = re.compile(r"\+?[0-9]+")
calls = []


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
        application.state.queue_lifespan_active = False


app = FastAPI(title="Voice Call Queue", lifespan=lifespan)


class CallRequest(BaseModel):
    user_id: str
    phone: str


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
    phone = request.phone.strip()
    if not PHONE_PATTERN.fullmatch(phone):
        raise HTTPException(status_code=400, detail="Phone must contain only digits, with an optional leading +.")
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
        phone = (row["phone"] or "").strip()
        if PHONE_PATTERN.fullmatch(phone):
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
