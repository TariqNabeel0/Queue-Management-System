import hmac
import json
import logging
from typing import Annotated

from fastapi import APIRouter, Header, Request

from app.errors import APIError

router = APIRouter(prefix="/webhooks", tags=["provider webhooks"])
logger = logging.getLogger(__name__)
MAX_WEBHOOK_BYTES = 256 * 1024


@router.post("/call-status")
async def call_status(request: Request, secret: Annotated[str | None, Header(alias="X-Webhook-Secret")] = None):
    expected = request.app.state.settings.webhook_shared_secret.get_secret_value()
    if not expected or secret is None or not hmac.compare_digest(secret.encode(), expected.encode()):
        logger.warning("Provider webhook authentication rejected")
        raise APIError(401, "invalid_webhook_secret", "Invalid webhook credentials")
    handler = request.app.state.integrations.webhook
    if handler is None:
        raise APIError(503, "webhook_unavailable", "Webhook processing is unavailable")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_WEBHOOK_BYTES:
            raise APIError(413, "webhook_too_large", "Webhook payload exceeds the size limit")
        body.extend(chunk)
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise APIError(422, "invalid_webhook", "Expected a JSON event object") from None
    if not isinstance(payload, dict):
        raise APIError(422, "invalid_webhook", "Expected a JSON event object")
    try:
        async with request.app.state.database.background_sessions.begin() as db:
            await handler(db, payload)
    except Exception as exc:
        logger.error("Provider webhook processing failed", extra={"error_type": type(exc).__name__})
        raise APIError(503, "webhook_processing_failed", "Webhook processing failed") from None
    return {"received": True}

