"""Structured JSON logging. Library code logs through `get_logger`; no print."""

from __future__ import annotations

import json
import logging
import re
import sys
from typing import Any

_RESERVED = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}
_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|Bearer\s+\S+|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16})"
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "msg": _SECRET.sub("[REDACTED]", record.getMessage()),
        }
        for k, v in record.__dict__.items():
            if k not in _RESERVED:
                out[k] = v
        if record.exc_info:
            out["exc"] = _SECRET.sub("[REDACTED]", self.formatException(record.exc_info))
        return json.dumps(out, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for noisy in ("edgar", "httpx", "httpcore", "sentence_transformers", "filelock", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
