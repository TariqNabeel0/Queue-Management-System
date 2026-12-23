import csv
import io
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="Voice Call Queue")

USERS = {"A", "B", "C"}
PHONE_PATTERN = re.compile(r"\+?[0-9]+")

calls = []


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
