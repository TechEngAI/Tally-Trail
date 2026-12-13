"""Structured JSON logging to stdout and the per-request ID context."""

import json
import logging
import sys
import uuid
from contextvars import ContextVar, Token
from datetime import UTC, datetime

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

# Extra fields copied from a log record into the JSON line when present.
_EXTRA_FIELDS = (
    "path", "method", "status", "duration_ms", "job_id", "kind", "attempt", "outcome",
)  # fmt: skip


def get_request_id() -> str | None:
    """The current request's ID, or None outside a request."""
    return _request_id.get()


def set_request_id(request_id: str | None) -> Token[str | None]:
    """Set the current request ID; returns a token for reset_request_id."""
    return _request_id.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore the request ID that was current before set_request_id."""
    _request_id.reset(token)


def resolve_request_id(incoming: str | None) -> str:
    """Use the incoming X-Request-ID if it is a valid UUID, otherwise generate a new one."""
    if incoming:
        try:
            uuid.UUID(incoming)
        except ValueError:
            pass
        else:
            return incoming
    return str(uuid.uuid4())


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts, level, msg, request_id and access fields."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        line: dict[str, object] = {
            "ts": ts,
            "level": record.levelname,
            "msg": record.getMessage(),
            "logger": record.name,
            "request_id": getattr(record, "request_id", None) or get_request_id(),
        }
        for name in _EXTRA_FIELDS:
            if hasattr(record, name):
                line[name] = getattr(record, name)
        if record.exc_info:
            line["exc"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False, default=str)


def configure_logging(level: str) -> None:
    """Send all logs to stdout as JSON at the given level. Safe to call more than once."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
