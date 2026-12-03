"""Logging setup. Safe to call repeatedly (tests and the worker call it more than once).

Every record passes through a redaction filter that masks API keys, bearer tokens
and passwords in connection URLs, so a stray exception message cannot leak secrets.
LOG_FORMAT=json emits one JSON object per line for log aggregators.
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
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{8,}"), r"\1 ***"),                   # bearer tokens
    (re.compile(r"(?i)\b(api[_-]?key|password|secret|token)=([^&\s]+)"), r"\1=***"),    # query/kv secrets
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


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    global _CONFIGURED
    root = logging.getLogger("research_room")
    root.setLevel(level)
    if not _CONFIGURED:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter(LOG_FORMAT))
        handler.addFilter(RedactingFilter())
        root.addHandler(handler)
        root.propagate = False
        _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"research_room.{name}")
