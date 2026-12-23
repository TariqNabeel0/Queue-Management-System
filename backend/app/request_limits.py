from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import APIError


class UploadSizeLimit:
    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != "/api/calls/upload" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        error = APIError(413, "file_too_large", "CSV exceeds the upload size limit")
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and len(length) < 20 and int(length) > self.max_bytes:
            response = JSONResponse({"error": error.detail}, status_code=413)
            await response(scope, receive, send)
            return

        size = 0

        async def bounded_receive() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > self.max_bytes:
                raise error
            return message

        await self.app(scope, bounded_receive, send)

