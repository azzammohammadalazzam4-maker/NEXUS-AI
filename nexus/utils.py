"""Small shared helpers used across NEXUS."""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

SECRET_PATTERNS = [
    re.compile(r"(sk-[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(?i)(api[_-]?key[\"'\s:=]+)([A-Za-z0-9_\-]{8,})"),
    re.compile(r"(?i)(authorization:\s*bearer\s+)(\S+)"),
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:16]
    return f"{prefix}{raw}" if prefix else raw


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def redact(text: str) -> str:
    """Remove credential-looking values from text before logging or returning it."""
    if not text:
        return text
    cleaned = SECRET_PATTERNS[0].sub("[REDACTED]", text)
    cleaned = SECRET_PATTERNS[1].sub(lambda m: f"{m.group(1)}[REDACTED]", cleaned)
    cleaned = SECRET_PATTERNS[2].sub(lambda m: f"{m.group(1)}[REDACTED]", cleaned)
    return cleaned


def redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_obj(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_obj(v) for v in value]
    return value


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class Timer:
    """Context manager returning elapsed milliseconds in ``.elapsed_ms``."""

    def __init__(self) -> None:
        self.started = time.perf_counter()
        self.elapsed_ms = 0.0

    def __enter__(self) -> Timer:
        return self

    def __exit__(self, *exc: object) -> None:
        self.elapsed_ms = round((time.perf_counter() - self.started) * 1000, 2)


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def human_bytes(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024.0:
            return f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} PB"
