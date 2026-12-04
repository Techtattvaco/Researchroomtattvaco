"""Request size limit, applied before any body is parsed (SR-11).

FastAPI parses a multipart upload (spooling the whole file) before the endpoint runs, so a size
check inside the endpoint comes too late: a huge request has already been read. This ASGI
middleware sits in front of the app:

1. A request whose ``Content-Length`` is over the limit is refused with 413 before anything is
   read.
2. Otherwise the body is counted as it streams in, so a missing or false ``Content-Length``
   (chunked uploads) can't get past it. Once the limit is passed, reading stops: the app's
   parser gets an error, and whatever it would have answered is replaced by the same 413.

The limit is the upload limit plus a small allowance for the multipart framing around the file.
The service still checks the file's own size (``document_service.upload_document``).
"""

from __future__ import annotations

import json

MULTIPART_ALLOWANCE = 1024 * 1024  # form fields and boundaries around the file


class RequestTooLarge(Exception):
    """Raised into the app's body reader once the limit is passed."""


class BodySizeLimit:
    def __init__(self, app, max_bytes: int, message: str) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.body = json.dumps({"error": "RequestTooLarge", "message": message}).encode()

    async def _refuse(self, send) -> None:
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(self.body)).encode()),
                                (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": self.body})

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                too_big = int(declared) > self.max_bytes
            except ValueError:
                too_big = False  # the server rejects a malformed header itself
            if too_big:
                await self._refuse(send)
                return

        received, exceeded, started = 0, False, False

        async def counted_receive():
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    exceeded = True
                    raise RequestTooLarge()
            return message

        async def guarded_send(message):
            nonlocal started
            if not exceeded:
                await send(message)
                return
            if message["type"] == "http.response.start" and not started:
                started = True
                await self._refuse(send)
            # the app's own reply to the broken read is dropped

        try:
            await self.app(scope, counted_receive, guarded_send)
        except RequestTooLarge:
            if not started:
                await self._refuse(send)
