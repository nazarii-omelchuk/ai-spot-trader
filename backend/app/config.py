"""Application configuration.

Settings are loaded from environment variables and the ``backend/.env`` file.
Secrets are wrapped in ``SecretStr`` so they never leak into logs or reprs.
"""
from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ directory (config.py -> app/ -> backend/)
BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application ---
    app_name: str = "AI Spot Trader"
    app_version: str = "0.1.0"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    log_file: str = "logs/app.log"

    # --- Database ---
    database_url: str = "sqlite+aiosqlite:///./data/trader.db"

    # --- Binance ---
    binance_api_key: SecretStr = SecretStr("")
    binance_api_secret: SecretStr = SecretStr("")
    binance_tld: str = "com"  # "com" (global) or "us"
    binance_rest_timeout: float = 15.0
    binance_ws_timeout: float = 30.0

    # --- Trading safety (hard gates for PHASE 7) ---
    paper_mode: bool = True
    live_trading_enabled: bool = False

    # --- Local authentication ---
    auth_token_ttl_hours: int = 24
    password_min_length: int = 8

    # --- Runtime (set by lifespan, not from env) ---
    started_at_ts: float = 0.0

    @property
    def binance_api_key_value(self) -> str:
        return self.binance_api_key.get_secret_value()

    @property
    def binance_api_secret_value(self) -> str:
        return self.binance_api_secret.get_secret_value()

    @property
    def binance_configured(self) -> bool:
        return bool(self.binance_api_key_value and self.binance_api_secret_value)

    @property
    def logs_dir(self) -> Path:
        return BASE_DIR / "logs"

    @property
    def data_dir(self) -> Path:
        return BASE_DIR / "data"


settings = Settings()
