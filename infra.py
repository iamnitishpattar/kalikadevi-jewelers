"""
Shared infrastructure utilities for Kalikadevi Jewelers:
- Structured JSON logging to stdout (Render Log Streams friendly)
- Bounded HTTP fetch helper with exponential backoff retry on transient errors
"""

from __future__ import annotations

import json
import logging
import sys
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


def http_fetch_with_retry(
    req: urllib.request.Request,
    *,
    timeout: float = 8.0,
    attempts: int = 2,
    backoff: float = 0.4,
    max_bytes: int = 512_000,
) -> tuple[int, bytes]:
    """
    Execute a urllib request with bounded body read and retry on transient network/5xx failures.
    Does not retry 4xx HTTP errors so bad credentials/inputs fail fast.
    """
    logger = get_logger("kalikadevi.http")
    last_exc: Exception | None = None
    tries = max(1, attempts)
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
            if attempt >= tries:
                raise
            last_exc = exc
            logger.warning(
                "Transient network error, retrying",
                extra={"extra_data": {"url": req.full_url, "err": str(exc)[:120], "attempt": attempt}},
            )
        time.sleep(backoff * attempt)
    if last_exc:
        raise last_exc
    raise RuntimeError("http_fetch_with_retry exhausted attempts")
