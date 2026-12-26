"""Outbound call execution using Ravan's authenticated session-detail API."""

import asyncio
import logging
import re
from decimal import Decimal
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
MAX_EARLY_HINTS = 256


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
        data = response.json(parse_float=Decimal)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


class RavanProvider:
    def __init__(self, settings: QueueSettings, client: httpx.AsyncClient, *,
                 on_session=None, on_detail=None, on_event=None):
        self.settings = settings
        self.client = client
        self.session_ids: dict[int, str] = {}
        self._completion_hints: dict[str, asyncio.Event] = {}
        self._early_hints: dict[str, float] = {}
        self._creating = 0
        self.on_session = on_session or (lambda *_: None)
        self.on_detail = on_detail or (lambda *_: None)
        self.on_event = on_event or (lambda *_: None)

    def notify_completion(self, provider_id: str) -> None:
        hint = self._completion_hints.get(provider_id)
        if hint is not None:
            hint.set()
        elif self._creating and provider_id not in self._early_hints:
            if len(self._early_hints) >= MAX_EARLY_HINTS:
                del self._early_hints[next(iter(self._early_hints))]
            self._early_hints[provider_id] = (
                asyncio.get_running_loop().time() + self.settings.request_timeout
            )

    async def __call__(self, call: dict) -> bool | None:
        call_id = call["id"]
        if not E164.fullmatch(call["phone"]):
            logger.info("provider_create_rejected call_id=%s reason=destination_format", call_id)
            return False

        self._creating += 1
        try:
            async with asyncio.timeout(self.settings.request_timeout):
                response = await self.client.post(CREATE_PATH, json={
                    "type": "outbound_call",
                    "agent_id": self.settings.ravan_agent_id,
                    "from_phone_number": self.settings.ravan_from_phone,
                    "to_phone_number": call["phone"],
                })
        except (httpx.RequestError, TimeoutError) as error:
            self.on_event("create", "timeout_or_connection")
            logger.warning("provider_create_uncertain call_id=%s error_type=%s", call_id, type(error).__name__)
            return None
        finally:
            self._creating -= 1

        if response.status_code in REJECTED:
            self.on_event("create", f"http_{response.status_code}")
            logger.warning("provider_create_rejected call_id=%s http_status=%s", call_id, response.status_code)
            return False
        if not response.is_success:
            self.on_event("create", f"http_{response.status_code}")
            logger.warning("provider_create_uncertain call_id=%s http_status=%s", call_id, response.status_code)
            return None

        body = response_object(response)
        payload = body.get("data") if body is not None and isinstance(body.get("data"), dict) else body
        provider_id = session_uuid(payload.get("session_id")) if payload is not None else None
        if body is not None and body.get("success") is False and "session_id" not in payload:
            self.on_event("create", "rejected")
            logger.warning("provider_create_rejected call_id=%s reason=provider_rejection", call_id)
            return False
        if body is None or body.get("success") is not True or provider_id is None:
            self.on_event("create", "invalid_response")
            logger.warning("provider_create_uncertain call_id=%s reason=invalid_create_response", call_id)
            return None

        self.on_session(call_id, provider_id)
        self.on_event("create", "ok")
        self.session_ids[call_id] = provider_id
        hint = asyncio.Event()
        self._completion_hints[provider_id] = hint
        if self._early_hints.pop(provider_id, 0) > asyncio.get_running_loop().time():
            hint.set()
        try:
            return await self._wait_for_terminal(call_id, provider_id, hint)
        finally:
            self._completion_hints.pop(provider_id, None)
            self.session_ids.pop(call_id, None)

    async def _wait_for_terminal(self, call_id: int, provider_id: str, hint: asyncio.Event) -> bool:
        consecutive_lookup_error = False
        hint_used = False
        org_id = self.settings.ravan_org_id
        while True:
            trigger = "polling"
            if hint_used:
                await asyncio.sleep(self.settings.status_poll_interval)
            else:
                try:
                    async with asyncio.timeout(self.settings.status_poll_interval):
                        await hint.wait()
                except TimeoutError:
                    pass
                else:
                    hint_used = True
                    trigger = "webhook"
            try:
                async with asyncio.timeout(self.settings.request_timeout):
                    detail = await self.client.get(f"{DETAIL_PATH}/{provider_id}")
                result = response_object(detail) if detail.is_success else None
            except (httpx.RequestError, TimeoutError):
                result = None
            data = result.get("data") if result and result.get("success") is True else None
            if (
                not isinstance(data, dict)
                or session_uuid(data.get("id")) != provider_id
                or (org_id is not None and session_uuid(data.get("organization_id")) != str(org_id))
            ):
                if not consecutive_lookup_error:
                    self.on_event("scheduler_detail", "unconfirmed")
                    logger.warning("provider_lookup_unconfirmed call_id=%s slot_retained=true", call_id)
                consecutive_lookup_error = True
                continue
            consecutive_lookup_error = False
            status = data.get("status")
            self.on_event("scheduler_detail", "ok")
            self.on_detail(call_id, data, trigger if isinstance(status, str) and status in TERMINAL else None)
            if isinstance(status, str) and status in TERMINAL:
                logger.info("provider_terminal_confirmed call_id=%s trigger=%s provider_status=%s",
                            call_id, trigger, status)
                return TERMINAL[status]
