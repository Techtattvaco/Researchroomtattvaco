"""Document file storage: local folder and Supabase Storage (over a fake HTTP session)."""

from __future__ import annotations

import json

import pytest

from config import ConfigurationError, load_settings
from integrations import file_store
from integrations.file_store import FileNotStored, FileStoreError, LocalFileStore, SupabaseFileStore
from schemas.research import ResearchInput
from services import document_service as docs
from services import research_service, source_service
from services.research_service import NotFoundError
from tests.fixtures.documents import PORT_TEXT, make_pdf
from tests.fixtures.openalex import work
from integrations.sources.openalex import normalize_work


class FakeResponse:
    def __init__(self, status: int, body: bytes | dict = b""):
        self.status_code = status
        self.ok = 200 <= status < 300
        self.content = json.dumps(body).encode() if isinstance(body, dict) else body

    def json(self):
        return json.loads(self.content)


class FakeStorage:
    """A fake Supabase Storage REST endpoint (requests.Session-like)."""

    def __init__(self):
        self.headers: dict = {}
        self.objects: dict[str, bytes] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail_with: int | None = None

    def _key(self, url: str) -> str:
        return url.split("/object/documents/", 1)[1]

    def post(self, url, data, timeout, headers):
        self.calls.append(("POST", url))
        if self.fail_with:
            return FakeResponse(self.fail_with, {"error": "boom"})
        key = self._key(url)
        if key in self.objects:
            return FakeResponse(400, {"statusCode": "409", "error": "Duplicate", "message": "The resource already exists"})
        self.objects[key] = data
        return FakeResponse(200, {"Key": key})

    def get(self, url, timeout):
        self.calls.append(("GET", url))
        key = self._key(url)
        if key not in self.objects:
            return FakeResponse(400, {"statusCode": "404", "error": "not_found", "message": "Object not found"})
        return FakeResponse(200, self.objects[key])

    def head(self, url, timeout):
        return FakeResponse(200 if self._key(url) in self.objects else 400)

    def delete(self, url, json, timeout):
        self.calls.append(("DELETE", url))
        for key in json["prefixes"]:
            self.objects.pop(key, None)
        return FakeResponse(200, [])


def supabase_store(fake: FakeStorage) -> SupabaseFileStore:
    return SupabaseFileStore("https://proj.supabase.co/", "sb_secret_test", "documents", session=fake)


# --- Stores on their own ------------------------------------------------------------------


def test_local_store_round_trip_and_private_files(tmp_path):
    store = LocalFileStore(tmp_path)
    store.put("documents/abc.pdf", b"%PDF-1", "application/pdf")
    store.put("documents/abc.pdf", b"ignored: same key, same content", "application/pdf")
    assert store.get("documents/abc.pdf") == b"%PDF-1"
    assert oct((tmp_path / "documents" / "abc.pdf").stat().st_mode & 0o777) == "0o600"
    store.delete("documents/abc.pdf")
    assert not store.exists("documents/abc.pdf")
    with pytest.raises(FileNotStored):
        store.get("documents/abc.pdf")


@pytest.mark.parametrize("bad", ["", "/etc/passwd", "documents/../secrets", "documents//x", "./x"])
def test_store_keys_cannot_escape(tmp_path, bad):
    with pytest.raises(FileStoreError):
        LocalFileStore(tmp_path).put(bad, b"x", "text/plain")
    with pytest.raises(FileStoreError):
        supabase_store(FakeStorage()).put(bad, b"x", "text/plain")


def test_supabase_store_uses_secret_key_and_private_bucket():
    fake = FakeStorage()
    store = supabase_store(fake)
    assert fake.headers["Authorization"] == "Bearer sb_secret_test" and fake.headers["apikey"] == "sb_secret_test"
    store.put("documents/abc.pdf", b"%PDF-1", "application/pdf")
    store.put("documents/abc.pdf", b"%PDF-1", "application/pdf")  # duplicate: fine (content-addressed)
    assert fake.calls[0] == ("POST", "https://proj.supabase.co/storage/v1/object/documents/documents/abc.pdf")
    assert store.exists("documents/abc.pdf") and store.get("documents/abc.pdf") == b"%PDF-1"
    store.delete("documents/abc.pdf")
    assert not store.exists("documents/abc.pdf")
    with pytest.raises(FileNotStored):
        store.get("documents/abc.pdf")


def test_supabase_errors_are_reported_without_the_key():
    fake = FakeStorage()
    fake.fail_with = 401
    with pytest.raises(FileStoreError) as err:
        supabase_store(fake).put("documents/abc.pdf", b"x", "application/pdf")
    assert "HTTP 401" in err.value.user_message and "sb_secret" not in err.value.user_message


def test_supabase_storage_needs_url_and_secret(monkeypatch):
    monkeypatch.setenv("FILE_STORAGE", "supabase")
    with pytest.raises(ConfigurationError, match="SUPABASE_SECRET_KEY"):
        load_settings()
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_test")
    settings = load_settings()
    assert isinstance(file_store.build_file_store(settings), SupabaseFileStore)
    assert "sb_secret_test" not in repr(settings)
    monkeypatch.setenv("FILE_STORAGE", "s3")
    with pytest.raises(ConfigurationError, match="FILE_STORAGE"):
        load_settings()


# --- Documents through the store -------------------------------------------------------------


@pytest.fixture
def cloud(monkeypatch, migrated_db):
    fake = FakeStorage()
    monkeypatch.setattr(file_store, "_override", supabase_store(fake))
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did monsoons shape trade?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    return fake, sid, src


def test_upload_download_delete_through_supabase(cloud):
    fake, sid, src = cloud
    data = make_pdf([PORT_TEXT])
    result = docs.upload_document(sid, src, "port.pdf", data)
    assert result.status == "completed"
    [key] = fake.objects
    assert key.startswith("documents/") and key.endswith(".pdf") and fake.objects[key] == data

    stored = docs.read_document_file(result.document_id)
    assert (stored.filename, stored.mime_type, stored.data) == ("port.pdf", "application/pdf", data)

    details = docs.delete_document(result.document_id, "duplicate scan")
    assert details["file_removed"] and fake.objects == {}


def test_missing_file_is_reported_but_text_remains(cloud):
    fake, sid, src = cloud
    result = docs.upload_document(sid, src, "port.pdf", make_pdf([PORT_TEXT]))
    fake.objects.clear()
    with pytest.raises(NotFoundError, match="no longer stored"):
        docs.read_document_file(result.document_id)
    assert docs.document_chunks(result.document_id), "extracted passages are kept in the database"


def test_storage_failure_stops_the_upload_cleanly(cloud):
    fake, sid, src = cloud
    fake.fail_with = 503
    with pytest.raises(FileStoreError, match="HTTP 503"):
        docs.upload_document(sid, src, "port.pdf", make_pdf([PORT_TEXT]))
    assert docs.session_documents(sid) == [], "no document record without a stored file"


def test_copy_local_files_into_supabase(monkeypatch, migrated_db, tmp_path, capsys):
    from ops import copy_files_to_storage

    sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did monsoons shape trade?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    data = make_pdf([PORT_TEXT])
    docs.upload_document(sid, src, "port.pdf", data)  # stored locally (default)

    fake = FakeStorage()
    monkeypatch.setenv("FILE_STORAGE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_test")
    from config import reset_settings_cache
    reset_settings_cache()
    monkeypatch.setattr(file_store, "build_file_store", lambda settings=None: supabase_store(fake))
    monkeypatch.setattr(copy_files_to_storage, "build_file_store", lambda settings=None: supabase_store(fake))

    assert copy_files_to_storage.main([]) == 0
    assert fake.objects == {} and "Dry run" in capsys.readouterr().out
    assert copy_files_to_storage.main(["--apply"]) == 0
    assert list(fake.objects.values()) == [data]
    copy_files_to_storage.main(["--apply"])
    assert "1 already stored" in capsys.readouterr().out
