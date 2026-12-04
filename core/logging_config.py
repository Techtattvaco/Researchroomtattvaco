"""Logging setup. Safe to call repeatedly (tests and the worker call it more than once).

Every record passes through a redaction filter that masks API keys (OpenAI-style, Groq,
Anthropic, Google ``AIza…``, Supabase ``sb_secret_…``), JWTs, bearer tokens, ``key=``-style
query values and passwords in connection URLs, so a stray exception message cannot leak
secrets. ``create_app`` calls ``configure_logging`` at startup (SR-01). The filter is attached
to Research Room's handler and also to the root and uvicorn handlers, so library loggers
(httpx, uvicorn access logs) are masked too. LOG_FORMAT=json emits one JSON object per line.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

_CONFIGURED = False
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

_REDACTIONS = [
    (re.compile(r"\b(gsk|sk|sk-proj|sk-ant)[-_][A-Za-z0-9_\-]{8,}"), r"\1-***"),       # provider API keys
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), "AIza***"),                             # Google API keys
    (re.compile(r"\b(sb_secret)_[A-Za-z0-9_\-]{8,}"), r"\1_***"),                       # Supabase secret keys
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), "eyJ***"),  # JWTs
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{8,}"), r"\1 ***"),                   # bearer tokens
    (re.compile(r"(?i)\b(api[_-]?key|key|password|secret|token)=([^&\s]+)"), r"\1=***"),  # query/kv secrets
    (re.compile(r"(\w+(?:\+\w+)?://[^:/\s@]+):([^@\s]+)@"), r"\1:***@"),                 # passwords in URLs
]


def redact(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if record.exc_info:
            message += "\n" + logging.Formatter().formatException(record.exc_info)
            record.exc_info = None
            record.exc_text = None
        record.msg, record.args = redact(message), ()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                           "level": record.levelname, "logger": record.name, "message": record.getMessage()},
                          ensure_ascii=False)


# Library loggers whose own handlers (set up by uvicorn before the app loads) also get the filter.
_OTHER_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


def _handler(fmt: str) -> logging.Handler:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter(LOG_FORMAT))
    handler.addFilter(RedactingFilter())
    return handler


def _add_filter(handler: logging.Handler) -> None:
    if not any(isinstance(f, RedactingFilter) for f in handler.filters):
        handler.addFilter(RedactingFilter())


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    global _CONFIGURED
    app_logger = logging.getLogger("research_room")
    app_logger.setLevel(level)
    if not _CONFIGURED:
        app_logger.addHandler(_handler(fmt))
        app_logger.propagate = False
        root = logging.getLogger()
        if not root.handlers:  # otherwise library warnings go to Python's unfiltered last-resort handler
            root.addHandler(_handler(fmt))
        _CONFIGURED = True
    for logger in (logging.getLogger(), *(logging.getLogger(n) for n in _OTHER_LOGGERS)):
        for handler in logger.handlers:
            _add_filter(handler)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"research_room.{name}")
