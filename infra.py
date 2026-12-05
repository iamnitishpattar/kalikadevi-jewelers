"""
Shared infrastructure utilities for Kalikadevi Jewelers:
- Structured JSON logging to stdout (Render Log Streams friendly)
- Bounded HTTP fetch helper with timeouts, exponential backoff, and duplicate-delivery protection
- In-memory TTL idempotency registry for webhook/dispatch deduplication
"""

from __future__ import annotations

import json
import logging
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone


class _JsonLogFormatter(logging.Formatter):
    """Render concise structured JSON lines suitable for cloud log aggregation."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra = getattr(record, "extra_data", None)
        if isinstance(extra, dict):
            for k, v in extra.items():
                if v is not None:
                    payload[k] = v
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def get_logger(name: str = "kalikadevi") -> logging.Logger:
    """Return a structured JSON logger configured once per process."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(_JsonLogFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


_DEDUPE_LOCK = threading.Lock()
_DEDUPE_SEEN: dict[str, float] = {}


def claim_idempotency_key(key: str, ttl_sec: float = 300.0) -> bool:
    """
    Atomically claim a short-lived idempotency key to prevent duplicate webhook/dispatch delivery.
    Returns True if newly claimed, False if already seen within ttl_sec.
    """
    if not key:
        return True
    now = time.monotonic()
    with _DEDUPE_LOCK:
        if len(_DEDUPE_SEEN) > 2000:
            expired = [k for k, exp in _DEDUPE_SEEN.items() if exp <= now]
            for k in expired:
                del _DEDUPE_SEEN[k]
        exp = _DEDUPE_SEEN.get(key)
        if exp is not None and exp > now:
            return False
        _DEDUPE_SEEN[key] = now + ttl_sec
        return True


def _is_timeout_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, urllib.error.URLError) and _is_timeout_error(exc.reason):
        return True
    return "timed out" in str(exc).lower()


def http_fetch_with_retry(
    req: urllib.request.Request,
    *,
    timeout: float = 8.0,
    attempts: int = 2,
    backoff: float = 0.4,
    max_bytes: int = 512_000,
    idempotent: bool | None = None,
) -> tuple[int, bytes]:
    """
    Execute a urllib request with bounded body read and exponential backoff retries.
    - Reads idempotency automatically: GET/HEAD/PUT/DELETE or requests carrying Idempotency-Key
      safely retry on 5xx and timeouts; plain POST without Idempotency-Key will NOT retry
      on read timeouts or ambiguous 5xx to prevent duplicate external emails/messages.
    - Never retries 4xx client errors.
    """
    logger = get_logger("kalikadevi.http")
    method = (req.get_method() or "GET").upper()
    has_idem_hdr = any(k.lower() == "idempotency-key" for k in req.headers)
    is_idempotent = (
        idempotent
        if idempotent is not None
        else (method in ("GET", "HEAD", "PUT", "DELETE") or has_idem_hdr)
    )

    last_exc: Exception | None = None
    tries = max(1, attempts) if is_idempotent else 1
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(getattr(resp, "status", 200)), resp.read(max_bytes)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt >= tries:
                raise
            last_exc = exc
            logger.warning(
                "Transient HTTP 5xx, retrying",
                extra={"extra_data": {"url": req.full_url, "status": exc.code, "attempt": attempt}},
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if not is_idempotent or attempt >= tries:
                raise
            last_exc = exc
            logger.warning(
                "Transient network error, retrying",
                extra={
                    "extra_data": {
                        "url": req.full_url,
                        "timeout": _is_timeout_error(exc),
                        "err": str(exc)[:120],
                        "attempt": attempt,
                    }
                },
            )
        time.sleep(backoff * (2 ** (attempt - 1)))
    if last_exc:
        raise last_exc
    raise RuntimeError("http_fetch_with_retry exhausted attempts")
