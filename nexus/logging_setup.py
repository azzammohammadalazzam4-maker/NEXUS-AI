"""Logging setup. Every record is passed through credential redaction."""

from __future__ import annotations

import json
import logging
import sys
from collections import deque

from nexus.utils import redact

_RESERVED = {
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename", "module",
    "exc_info", "exc_text", "stack_info", "lineno", "funcName", "created", "msecs",
    "relativeCreated", "thread", "threadName", "processName", "process", "message",
    "asctime", "taskName",
}


class RedactingFormatter(logging.Formatter):
    def __init__(self, json_mode: bool = False) -> None:
        super().__init__()
        self.json_mode = json_mode

    def format(self, record: logging.LogRecord) -> str:
        message = redact(record.getMessage())
        if self.json_mode:
            payload = {
                "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
                "level": record.levelname,
                "logger": record.name,
                "message": message,
            }
            extras = {k: v for k, v in record.__dict__.items() if k not in _RESERVED}
            if extras:
                payload["extra"] = extras
            if record.exc_info:
                payload["exception"] = redact(self.formatException(record.exc_info))
            return json.dumps(payload, ensure_ascii=False, default=str)
        line = f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<7} {record.name}: {message}"
        if record.exc_info:
            line += "\n" + redact(self.formatException(record.exc_info))
        return line


class RingBufferHandler(logging.Handler):
    """Keeps the most recent records so the dashboard can show real logs."""

    def __init__(self, capacity: int = 500) -> None:
        super().__init__()
        self.buffer: deque[dict] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.buffer.append(
                {
                    "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
                    "level": record.levelname,
                    "logger": record.name,
                    "message": redact(record.getMessage()),
                }
            )
        except Exception:  # pragma: no cover
            pass


_ring_buffer = RingBufferHandler()
_ring_buffer.setFormatter(logging.Formatter())


def get_recent_logs(limit: int = 200, level: str | None = None) -> list[dict]:
    records = list(_ring_buffer.buffer)[-limit:]
    if level:
        records = [r for r in records if r["level"] == level.upper()]
    return records


def configure_logging(level: str = "INFO", json_mode: bool = False) -> None:
    root = logging.getLogger()
    root.setLevel(level.upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingFormatter(json_mode=json_mode))
    root.addHandler(handler)
    if _ring_buffer not in root.handlers:
        root.addHandler(_ring_buffer)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
