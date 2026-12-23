from fastapi import Request

from app.models import CallRequest
from app.schemas import CallOutput


def public_provider_text(request: Request, value: str | None) -> str | None:
    if value is None:
        return None
    settings = request.app.state.settings
    for configured in (settings.ravan_api_key, settings.webhook_shared_secret, settings.jwt_secret):
        secret = configured.get_secret_value()
        if secret:
            value = value.replace(secret, "[redacted]")
    return value


def call_output(request: Request, call: CallRequest) -> CallOutput:
    output = CallOutput.model_validate(call)
    return output.model_copy(update={
        "last_error": public_provider_text(request, output.last_error),
        "provider_call_id": public_provider_text(request, output.provider_call_id),
    })

