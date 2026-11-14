"""Configuration and logging security tests."""
from __future__ import annotations

import logging


def test_secrets_not_in_repr(configure_env):
    from app.config import settings

    representation = repr(settings)
    assert "test-secret-key-0987654321" not in representation
    assert "test-public-key-1234567890" not in representation


def test_secret_accessors(configure_env):
    from app.config import settings

    assert settings.binance_api_secret_value == "test-secret-key-0987654321"
    assert settings.binance_api_key_value == "test-public-key-1234567890"
    assert settings.binance_configured is True


def test_sqlite_url_resolution_is_absolute_posix():
    from app.database import _resolve_sqlite_url

    url = _resolve_sqlite_url("sqlite+aiosqlite:///./data/trader.db")
    assert url.startswith("sqlite+aiosqlite:///")
    assert "trader.db" in url
    assert "\\" not in url
    assert url.split("///", 1)[1][1:2] in (":", "/")  # absolute path marker on Windows


def test_secret_filter_redacts_log_records():
    from app.core.logging import SecretFilter

    secret_filter = SecretFilter(["super-secret-value-xyz"])
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname=__file__, lineno=1,
        msg="connecting with key super-secret-value-xyz done", args=(), exc_info=None,
    )
    assert secret_filter.filter(record) is True
    assert "super-secret-value-xyz" not in record.getMessage()
    assert "***REDACTED***" in record.getMessage()


def test_secret_filter_ignores_short_values():
    from app.core.logging import SecretFilter

    secret_filter = SecretFilter(["abc"])
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname=__file__, lineno=1,
        msg="abc is here", args=(), exc_info=None,
    )
    assert secret_filter.filter(record) is True
    assert record.getMessage() == "abc is here"


def test_setup_logging_writes_file(configure_env):
    from app.core.logging import setup_logging
    from app.config import settings

    setup_logging()
    logging.getLogger("test_setup").info("log file check")
    assert (settings.logs_dir / "app.log").exists()
