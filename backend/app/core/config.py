"""Application configuration loaded from environment variables."""

from __future__ import annotations

import json
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings.

    The defaults are intentionally friendly for local development (SQLite +
    aiosqlite). Production should use PostgreSQL + asyncpg and set every secret
    through environment variables.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "LaplyGo API"
    app_version: str = "1.0.0"
    environment: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    # Database
    database_url: str = "sqlite+aiosqlite:///./laplygo.db"
    db_echo: bool = False
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    auto_create_tables: bool = False

    # Auth
    jwt_secret_key: str = "dev-only-change-me-before-deploying"
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "laplygo"
    access_token_expire_minutes: int = Field(default=60 * 24 * 7, ge=5)

    # CORS (comma separated or a JSON array string)
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:4173,http://127.0.0.1:4173"
    )

    # Frontend / billing
    frontend_url: str = "http://localhost:5173"
    checkout_success_url: str | None = None
    checkout_cancel_url: str | None = None

    # Payments / Merchant of Record
    payment_provider: str = "dodo"  # "dodo", "lemonsqueezy" or "generic"
    payment_webhook_secret: str = ""
    dodo_webhook_secret: str = ""
    lemonsqueezy_webhook_secret: str = ""
    webhook_tolerance_seconds: int = Field(default=300, ge=0)
    allow_unsigned_webhooks: bool = False
    monthly_product_id: str | None = None
    lifetime_product_id: str | None = None
    checkout_url_monthly: str | None = None
    checkout_url_lifetime: str | None = None
    monthly_price_cents: int = Field(default=500, ge=0)
    lifetime_price_cents: int = Field(default=4900, ge=0)
    currency: str = "USD"

    @property
    def cors_origin_list(self) -> list[str]:
        raw = (self.cors_origins or "").strip()
        if not raw:
            return []

        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]

        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}

    def webhook_secret_for(self, provider: str | None = None) -> str:
        key = (provider or self.payment_provider or "generic").lower()
        if key in {"dodo", "dodopayments", "dodo_payments"}:
            return self.dodo_webhook_secret or self.payment_webhook_secret
        if key in {"lemonsqueezy", "lemon-squeezy", "lemon_squeezy", "ls"}:
            return self.lemonsqueezy_webhook_secret or self.payment_webhook_secret
        return self.payment_webhook_secret

    def checkout_url_for(self, plan_type: str) -> str | None:
        if plan_type == "monthly":
            return self.checkout_url_monthly
        if plan_type == "lifetime":
            return self.checkout_url_lifetime
        return None

    def price_for(self, plan_type: str) -> int:
        return (
            self.lifetime_price_cents
            if plan_type == "lifetime"
            else self.monthly_price_cents
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
