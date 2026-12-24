"""Outbound call execution using Ravan's authenticated session-detail API."""

import asyncio
import logging
import re
from uuid import UUID

import httpx

from queue_config import QueueSettings

logger = logging.getLogger(__name__)
BASE_URL = "https://api.ravan.ai"
CREATE_PATH = "/api/v1/calling/create-call"
DETAIL_PATH = "/api/v1/calling/call-sessions-detail"
E164 = re.compile(r"\+[1-9][0-9]{1,14}")
REJECTED = {400, 401, 403, 404, 422, 429}
TERMINAL = {"completed": True, "failed": False, "busy": False, "no_answer": False, "voicemail": False}


def session_uuid(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return str(UUID(value))
    except ValueError:
        return None


def validate_live_settings(settings: QueueSettings) -> None:
    if not settings.ravan_api_key:
        raise ValueError("RAVAN_API_KEY is required in live mode")
    if session_uuid(settings.ravan_agent_id) is None:
        raise ValueError("RAVAN_AGENT_ID must be an agent UUID in live mode")
    if not E164.fullmatch(settings.ravan_from_phone):
        raise ValueError("RAVAN_FROM_PHONE must be in E.164 format in live mode")


def response_object(response: httpx.Response) -> dict | None:
    try:
        data = response.json()
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


class RavanProvider:
    def __init__(self, settings: QueueSettings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.session_ids: dict[int, str] = {}
        self.waiters: dict[str, asyncio.Future] = {}

    async def __call__(self, call: dict) -> bool | None:
        call_id = call["id"]
        if not E164.fullmatch(call["phone"]):
            logger.info("provider_create_rejected call_id=%s reason=destination_format", call_id)
            return False

        try:
            async with asyncio.timeout(self.settings.request_timeout):
                response = await self.client.post(CREATE_PATH, json={
                    "type": "outbound_call",
                    "agent_id": self.settings.ravan_agent_id,
                    "from_phone_number": self.settings.ravan_from_phone,
                    "to_phone_number": call["phone"],
                })
        except (httpx.RequestError, TimeoutError) as error:
            logger.warning("provider_create_uncertain call_id=%s error_type=%s", call_id, type(error).__name__)
            return None

        if response.status_code in REJECTED:
            logger.warning("provider_create_rejected call_id=%s http_status=%s", call_id, response.status_code)
            return False
        if not response.is_success:
            logger.warning("provider_create_uncertain call_id=%s http_status=%s", call_id, response.status_code)
            return None

        body = response_object(response)
        payload = body.get("data") if body is not None and isinstance(body.get("data"), dict) else body
        provider_id = session_uuid(payload.get("session_id")) if payload is not None else None
        if body is not None and body.get("success") is False and "session_id" not in payload:
            logger.warning("provider_create_rejected call_id=%s reason=provider_rejection", call_id)
            return False
        if body is None or body.get("success") is not True or provider_id is None:
            logger.warning("provider_create_uncertain call_id=%s reason=invalid_create_response", call_id)
            return None

        self.session_ids[call_id] = provider_id
        waiter = asyncio.get_running_loop().create_future()
        self.waiters[provider_id] = waiter
        try:
            consecutive_lookup_error = False
            while True:
                try:
                    return await asyncio.wait_for(asyncio.shield(waiter), self.settings.status_poll_interval)
                except TimeoutError:
                    pass
                try:
                    async with asyncio.timeout(self.settings.request_timeout):
                        detail = await self.client.get(f"{DETAIL_PATH}/{provider_id}")
                    result = response_object(detail) if detail.is_success else None
                except (httpx.RequestError, TimeoutError):
                    result = None
                data = result.get("data") if result and result.get("success") is True else None
                if not isinstance(data, dict) or session_uuid(data.get("id")) != provider_id:
                    if not consecutive_lookup_error:
                        logger.warning("provider_lookup_unconfirmed call_id=%s slot_retained=true", call_id)
                    consecutive_lookup_error = True
                    continue
                consecutive_lookup_error = False
                status = data.get("status")
                if isinstance(status, str) and status in TERMINAL:
                    logger.info("call_finished_by_backup_check call_id=%s status=%s", call_id, status)
                    return TERMINAL[status]
        finally:
            self.waiters.pop(provider_id, None)

    def deliver(self, session_id: object, status: object) -> str:
        session = session_uuid(session_id)
        waiter = self.waiters.get(session)
        if waiter is None or waiter.done():
            return "already_finished" if session in self.session_ids.values() else "unknown_session"
        outcome = status.strip().lower().replace("-", "_") if isinstance(status, str) else None
        if outcome not in TERMINAL:
            return "status_not_final"
        waiter.set_result(TERMINAL[outcome])
        return "updated"
