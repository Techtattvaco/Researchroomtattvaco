"""SR-11: an oversized request is refused before its body is read or parsed."""

import asyncio
import json

from fastapi.testclient import TestClient

from api.limits import MULTIPART_ALLOWANCE, BodySizeLimit
from config import reset_settings_cache
from tests.integration import test_api
from tests.integration.test_api import bearer, token
from tests.integration.test_api_documents import setup_session, upload

oidc = test_api.oidc  # the signed-in API client fixture

LIMIT = 1000


def _app_reading_everything(seen: list):
    """Stands in for FastAPI's parser: reads the whole body, then answers 200."""
    async def app(scope, receive, send):
        while True:
            message = await receive()
            seen.append(len(message.get("body", b"")))
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})
    return app


def _call(middleware, headers, chunks):
    sent, pulled = [], []

    async def receive():
        i = len(pulled)
        pulled.append(i)
        if i >= len(chunks):
            return {"type": "http.disconnect"}
        return {"type": "http.request", "body": chunks[i], "more_body": i < len(chunks) - 1}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/x", "headers": headers}
    asyncio.run(middleware(scope, receive, send))
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, body, pulled


def test_declared_length_over_the_limit_is_refused_without_reading():
    seen: list = []
    mw = BodySizeLimit(_app_reading_everything(seen), LIMIT, "Too large.")
    status, body, pulled = _call(mw, [(b"content-length", b"5000")], [b"x" * 5000])
    assert status == 413 and json.loads(body)["message"] == "Too large."
    assert pulled == [] and seen == [], "nothing was read and the app never ran"


def test_streamed_body_without_a_length_is_stopped_at_the_limit():
    seen: list = []
    mw = BodySizeLimit(_app_reading_everything(seen), LIMIT, "Too large.")
    chunks = [b"x" * 400] * 10  # 4,000 bytes, no Content-Length (chunked)
    status, body, pulled = _call(mw, [], chunks)
    assert status == 413 and json.loads(body)["error"] == "RequestTooLarge"
    assert len(pulled) == 3, "reading stopped at the chunk that passed the limit"


def test_a_false_small_length_does_not_help():
    seen: list = []
    mw = BodySizeLimit(_app_reading_everything(seen), LIMIT, "Too large.")
    status, _, pulled = _call(mw, [(b"content-length", b"10")], [b"x" * 600] * 5)
    assert status == 413 and len(pulled) == 2


def test_a_body_within_the_limit_passes_untouched():
    seen: list = []
    mw = BodySizeLimit(_app_reading_everything(seen), LIMIT, "Too large.")
    status, body, _ = _call(mw, [(b"content-length", b"900")], [b"x" * 500, b"x" * 400])
    assert (status, body, seen) == (200, b"ok", [500, 400])


def test_real_app_refuses_an_oversized_upload_before_the_upload_code_runs(oidc, monkeypatch):
    from api.main import create_app
    from services import document_service

    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    reset_settings_cache()
    client = TestClient(create_app())
    h = bearer(token("res@example.test"))
    sid, src = setup_session(client, h)
    calls = []
    real = document_service.upload_document
    monkeypatch.setattr(document_service, "upload_document", lambda *a, **k: calls.append(1) or real(*a, **k))

    big = b"%PDF-1.4\n" + b"0" * (1024 * 1024 + MULTIPART_ALLOWANCE + 10)
    r = upload(client, h, sid, src, big, "big.pdf")
    assert r.status_code == 413 and "1 MB upload limit" in r.json()["message"]
    assert calls == [], "the upload service never ran"

    ok = upload(client, h, sid, src)  # a normal file still uploads
    assert ok.status_code == 201 and calls == [1]
