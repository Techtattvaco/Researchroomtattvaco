"""Text embeddings for search by meaning (AI-native Phase 6).

Services depend on the ``EmbeddingClient`` protocol, so the provider can be swapped or faked in
tests. The production client calls the ``embed`` Supabase Edge Function, which runs Supabase's
built-in ``gte-small`` model (384 dimensions, English, inputs truncated at 512 tokens).
It never logs the texts it embeds.
"""

from __future__ import annotations

import time
from typing import Protocol

import requests

from core.exceptions import ResearchRoomError

DIMENSIONS = 384
MODEL = "gte-small"
BATCH = 8  # texts per request: each Edge Function request has ~2 s of CPU


class EmbeddingError(ResearchRoomError):
    """Embedding failed. Callers fall back to keyword search; the message is safe to show."""

    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


class EmbeddingClient(Protocol):
    model: str

    def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector per text, in order. Raises ``EmbeddingError`` on failure."""
        ...


class SupabaseEmbeddingClient:
    model = MODEL

    def __init__(self, url: str, secret: str, *, timeout_seconds: float = 30.0, max_retries: int = 2,
                 session: requests.Session | None = None) -> None:
        self._url, self._secret = url, secret
        self._timeout, self._retries = timeout_seconds, max_retries
        self._http = session or requests.Session()

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            vectors.extend(self._batch(texts[start:start + BATCH]))
        return vectors

    def _batch(self, texts: list[str]) -> list[list[float]]:
        for attempt in range(self._retries + 1):
            try:
                resp = self._http.post(self._url, json={"inputs": texts}, timeout=self._timeout,
                                       headers={"x-embed-secret": self._secret})
            except requests.RequestException as exc:
                if attempt < self._retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise EmbeddingError("The embedding service could not be reached.") from exc
            if resp.status_code in (429, 500, 502, 503, 504, 546) and attempt < self._retries:
                time.sleep(1.5 * (attempt + 1))  # cold start or a busy worker
                continue
            if resp.status_code == 403:
                raise EmbeddingError("The embedding service refused the secret (check EMBEDDINGS_SECRET).")
            if resp.status_code != 200:
                raise EmbeddingError(f"The embedding service failed (HTTP {resp.status_code}).")
            vectors = (resp.json() or {}).get("embeddings")
            if not isinstance(vectors, list) or len(vectors) != len(texts) or \
                    any(len(v) != DIMENSIONS for v in vectors):
                raise EmbeddingError("The embedding service returned an unexpected response.")
            return [[float(x) for x in v] for v in vectors]
        raise EmbeddingError("The embedding service failed after retries.")


def build_client() -> EmbeddingClient | None:
    """The configured client, or None when search by meaning is off."""
    from config import get_settings

    settings = get_settings()
    if not settings.embeddings_ready:
        return None
    return SupabaseEmbeddingClient(settings.embeddings_url, settings.embeddings_secret)
