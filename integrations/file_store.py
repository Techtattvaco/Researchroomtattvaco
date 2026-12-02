"""Where uploaded document files live.

- ``LocalFileStore``: a private folder on this machine (``STORAGE_DIR/documents``). Fine for
  development and a single server with a persistent disk. Hosted platforms such as
  Streamlit Community Cloud and Render's free plan wipe it on restart.
- ``SupabaseFileStore``: a private Supabase Storage bucket, reached with the project's
  secret key from the server only. Files survive restarts and redeploys, and every server
  (Streamlit, API) sees the same files.

Keys look like ``documents/<sha256>.<ext>``: content-addressed, so writing the same key twice
is harmless and the uploaded filename is never used as a path.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from config import Settings, get_settings
from core.exceptions import ResearchRoomError


class FileStoreError(ResearchRoomError):
    """The file store could not complete an operation. The message is safe to show."""

    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


class FileNotStored(FileStoreError):
    pass


class FileStore(Protocol):
    name: str

    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    def get(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...


def _check_key(key: str) -> str:
    parts = key.split("/")
    if not key or key.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise FileStoreError(f"Invalid storage key: {key!r}")
    return key


class LocalFileStore:
    name = "local"

    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, key: str) -> Path:
        # Only the file name matters (content-addressed); this also resolves older records
        # that stored an absolute path before the storage folder moved.
        return self.root / "documents" / Path(_check_key(key)).name

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            return  # same hash, same bytes
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.exists():
            raise FileNotStored("The stored file is missing.")
        return path.read_bytes()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.exists():
            path.unlink()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()


class SupabaseFileStore:
    """Supabase Storage over its REST API, with the secret key (server-side only)."""

    name = "supabase"
    TIMEOUT = 60

    def __init__(self, url: str, secret_key: str, bucket: str, session=None) -> None:
        import requests

        self.base = f"{url.rstrip('/')}/storage/v1"
        self.bucket = bucket
        self.http = session or requests.Session()
        self.http.headers.update({"Authorization": f"Bearer {secret_key}", "apikey": secret_key})

    def _object(self, key: str) -> str:
        return f"{self.base}/object/{quote(self.bucket)}/{quote(_check_key(key))}"

    def _fail(self, action: str, response=None, exc: Exception | None = None) -> FileStoreError:
        detail = f"HTTP {response.status_code}" if response is not None else exc.__class__.__name__
        return FileStoreError(f"File storage could not {action} the file ({detail}).")

    def put(self, key: str, data: bytes, content_type: str) -> None:
        try:
            r = self.http.post(self._object(key), data=data, timeout=self.TIMEOUT,
                               headers={"Content-Type": content_type, "x-upsert": "false",
                                        "Cache-Control": "private, max-age=0"})
        except Exception as exc:
            raise self._fail("store", exc=exc) from None
        if r.ok or _already_exists(r):
            return
        raise self._fail("store", r)

    def get(self, key: str) -> bytes:
        try:
            r = self.http.get(self._object(key), timeout=self.TIMEOUT)
        except Exception as exc:
            raise self._fail("read", exc=exc) from None
        if r.status_code in (400, 404) and _not_found(r):
            raise FileNotStored("The stored file is missing.")
        if not r.ok:
            raise self._fail("read", r)
        return r.content

    def delete(self, key: str) -> None:
        try:
            r = self.http.delete(f"{self.base}/object/{quote(self.bucket)}", json={"prefixes": [_check_key(key)]},
                                 timeout=self.TIMEOUT)
        except Exception as exc:
            raise self._fail("delete", exc=exc) from None
        if not r.ok:
            raise self._fail("delete", r)

    def bucket_is_private(self) -> bool:
        """True when the bucket exists and is private. Raises FileStoreError if it can't be read."""
        try:
            r = self.http.get(f"{self.base}/bucket/{quote(self.bucket)}", timeout=self.TIMEOUT)
        except Exception as exc:
            raise self._fail("reach", exc=exc) from None
        if not r.ok:
            raise FileStoreError(f"Bucket {self.bucket!r} is not reachable (HTTP {r.status_code}). Create it as a "
                                 "private bucket in Supabase → Storage.")
        return not r.json().get("public", False)

    def exists(self, key: str) -> bool:
        try:
            r = self.http.head(self._object(key), timeout=self.TIMEOUT)
        except Exception as exc:
            raise self._fail("check", exc=exc) from None
        if r.status_code in (400, 404):
            return False
        if not r.ok:
            raise self._fail("check", r)
        return True


def _error_text(r) -> str:
    try:
        body = r.json()
    except ValueError:
        return ""
    return " ".join(str(body.get(k, "")) for k in ("error", "message", "statusCode")).lower()


def _already_exists(r) -> bool:
    return r.status_code in (400, 409) and ("duplicate" in _error_text(r) or "409" in _error_text(r))


def _not_found(r) -> bool:
    text = _error_text(r)
    return r.status_code == 404 or "not found" in text or "404" in text


def build_file_store(settings: Settings | None = None) -> FileStore:
    settings = settings or get_settings()
    if settings.file_storage == "supabase":
        return SupabaseFileStore(settings.supabase_url, settings.supabase_secret_key, settings.supabase_storage_bucket)
    return LocalFileStore(settings.storage_dir)


_override: FileStore | None = None


def get_file_store() -> FileStore:
    """The configured store. Tests may install another with ``use_file_store``."""
    return _override or build_file_store()


def use_file_store(store: FileStore | None) -> None:
    global _override
    _override = store
