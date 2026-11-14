"""Logging setup.

``SecretFilter`` scrubs configured secrets (Binance key/secret) from every
log record — defense in depth on top of ``SecretStr`` config fields.
"""
from __future__ import annotations

import logging
import logging.handlers

from app.config import settings

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


class SecretFilter(logging.Filter):
    """Remove known secret values from log records."""

    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        # Very short values would corrupt normal log text — require 8+ chars.
        self._secrets = [s for s in secrets if s and len(s) >= 8]

    def filter(self, record: logging.LogRecord) -> bool:
        if self._secrets:
            message = record.getMessage()
            redacted = message
            for secret in self._secrets:
                if secret in redacted:
                    redacted = redacted.replace(secret, "***REDACTED***")
            if redacted != message:
                record.msg = redacted
                record.args = ()
        return True


def build_secret_filter() -> SecretFilter:
    return SecretFilter([
        settings.binance_api_key_value,
        settings.binance_api_secret_value,
    ])


def setup_logging() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    settings.logs_dir.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(level)
    formatter = logging.Formatter(_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.addFilter(build_secret_filter())

    file_handler = logging.handlers.RotatingFileHandler(
        settings.logs_dir / "app.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(build_secret_filter())

    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(file_handler)
