"""Application settings.

All configuration comes from environment variables (see `.env.example`). Nothing
in this file contains a secret; real values live in the host's environment
(Render dashboard in staging/production, a local `.env` file in development).

Every external service (SMS, email, push, payments, KYC, storage, VIN lookup) is
chosen by a `*_DRIVER` setting. The `mock` drivers let the whole API run with no
third-party accounts, which is how local development, tests and the staging demo
work. Mock drivers are refused in production (see `_reject_mocks_in_production`).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "staging", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # --- General -----------------------------------------------------------------
    env: Environment = "local"
    app_name: str = "AutoScope API"
    api_prefix: str = "/api/v1"
    # Comma-separated list of origins allowed to call the API from a browser
    # (the admin dashboard and any web client). "*" is only accepted outside production.
    cors_origins: str = "*"

    # --- Database / cache --------------------------------------------------------
    # Accepts a plain `postgresql://` URL (what Neon and Render hand out); it is
    # rewritten to the psycopg 3 driver in `database_url_sync` below.
    database_url: str = "postgresql://autoscope:autoscope@127.0.0.1:5432/autoscope_dev"
    # Connections per process. Small Postgres tiers allow few connections in total (Azure
    # Burstable B1ms: about 50), so keep (pool + overflow) x processes under that limit.
    db_pool_size: int = 10
    db_max_overflow: int = 20
    # Seconds a request waits for a free connection before failing (SQLAlchemy's default is 30).
    db_pool_timeout: float = 10
    # Requests one process works on at once; the rest wait in a queue (app/core/concurrency.py).
    # Empty means half the connections ((pool + overflow) // 2), since a request can hold two
    # (its own session plus an event handler's), so a request let in always gets its
    # connections and the API cannot lock up under load (found by the Nov 2026 load test).
    max_concurrent_requests: int | None = None
    # Seconds a request may wait in that queue before getting 503 "busy, try again".
    request_queue_seconds: float = 10
    # Redis is optional in local/test (rate limits and chat fan-out fall back to memory).
    # Azure Cache for Redis needs TLS: rediss://:<access key>@<name>.redis.cache.windows.net:6380/0
    redis_url: str | None = None
    # "celery": push/SMS/e-mail are sent by the background worker (needs REDIS_URL and a
    # running worker). "inline": sent during the request (local development and tests).
    task_queue: Literal["inline", "celery"] = "inline"

    # --- Auth --------------------------------------------------------------------
    jwt_secret: str = Field(default="dev-only-change-me-dev-only-change-me")
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5
    # Send verification / sign-in / reset codes by SMS when the person has a phone number.
    # Turn off while the SMS sender ID is not approved: codes then go by e-mail only, and a
    # sign-up needs an e-mail address. Turn on again once Termii has approved the sender.
    otp_sms_enabled: bool = True
    # Outside production only: e-mail addresses on these domains (the seeded demo and staff
    # accounts, whose addresses do not exist) always get `mock_otp_code` and are never
    # e-mailed, so they keep working on staging once a real e-mail service is switched on.
    otp_test_email_domains: str = "demo.ng,autoscope.ng"
    # Failed password attempts before an account is temporarily locked.
    login_max_failures: int = 5
    # Business accounts and admins must pass a second factor (FR-1.6).
    admin_session_idle_minutes: int = 30

    # Turn off in tests that are not about rate limiting.
    rate_limit_enabled: bool = True

    # --- Integration drivers (see app/integrations) --------------------------------
    sms_driver: Literal["mock", "termii"] = "mock"
    email_driver: Literal["mock", "smtp"] = "mock"
    push_driver: Literal["mock", "fcm"] = "mock"
    payment_driver: Literal["mock", "paystack"] = "mock"
    # Youverify checks NIN / driver's licence and CAC numbers (see docs/INTEGRATIONS.md).
    kyc_driver: Literal["mock", "youverify"] = "mock"
    storage_driver: Literal["local", "s3", "azure"] = "local"
    vin_driver: Literal["mock", "nhtsa"] = "mock"
    # Google/Apple sign-in (FR-1.2). "live" checks real ID tokens against the client ids below.
    social_driver: Literal["mock", "live"] = "mock"

    # Fixed OTP accepted by the mock SMS driver so the demo and tests are repeatable.
    mock_otp_code: str = "123456"

    # --- Driver credentials: leave empty until you have the real keys --------------
    paystack_secret_key: str | None = None
    paystack_public_key: str | None = None
    termii_api_key: str | None = None
    termii_sender_id: str | None = None
    # Each Termii account has its own API address (shown on the Termii dashboard).
    termii_base_url: str = "https://v4.api.termii.com"
    # "dnd" reaches every number and is what Termii requires for OTPs and transactional
    # messages (Termii support switches it on per account); "generic" is promotional only.
    termii_channel: Literal["dnd", "generic"] = "dnd"
    # Youverify secret API key (dashboard: API & Webhooks). Sandbox and live keys differ.
    youverify_api_key: str | None = None
    youverify_base_url: str = "https://api.sandbox.youverify.co"  # live: https://api.youverify.co
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    email_from: str = "AutoScope <no-reply@autoscope.ng>"
    fcm_service_account_json: str | None = None
    # Agora voice calls (in-app calling). Both come from the Agora console project; the
    # certificate signs short-lived call tokens and must stay on the server.
    # Driving directions (Google Routes API), asked by the server so the app needs no key.
    # Use a server key restricted to this server's IP and to the Routes API only.
    google_routes_api_key: str | None = None
    agora_app_id: str | None = None
    agora_app_certificate: str | None = None
    # Comma-separated OAuth client ids whose ID tokens we accept. Google: the iOS, Android
    # and web client ids. Apple: the iOS bundle id (and the Services id if web sign-in is added).
    google_client_ids: str = ""
    apple_client_ids: str = ""
    # S3-compatible object storage (Cloudflare R2, Neon storage, AWS S3, MinIO...).
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_region: str = "auto"
    # Azure Blob Storage: the storage account's connection string (it must include the
    # AccountKey, used to sign short-lived download links) and the container name.
    azure_storage_connection_string: str | None = None
    azure_storage_container: str | None = None
    # Azure Monitor / Application Insights: requests, errors and logs (TSD monitoring).
    applicationinsights_connection_string: str | None = None
    local_storage_dir: str = "./.storage"

    # --- Business rules defaults (all editable from the admin dashboard) ------------
    default_hold_days: int = 3

    @property
    def database_url_sync(self) -> str:
        """The URL rewritten for SQLAlchemy + psycopg 3."""
        url = self.database_url
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def google_client_id_list(self) -> list[str]:
        return [c.strip() for c in self.google_client_ids.split(",") if c.strip()]

    @property
    def apple_client_id_list(self) -> list[str]:
        return [c.strip() for c in self.apple_client_ids.split(",") if c.strip()]

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @model_validator(mode="after")
    def _reject_mocks_in_production(self) -> Settings:
        """Refuse to boot in production with fake integrations or default secrets."""
        if self.task_queue == "celery" and not self.redis_url:
            raise ValueError("TASK_QUEUE=celery needs REDIS_URL (the worker's queue)")
        if not self.is_production:
            return self
        mocks = [
            name
            for name, value in {
                "SMS_DRIVER": self.sms_driver,
                "EMAIL_DRIVER": self.email_driver,
                "PUSH_DRIVER": self.push_driver,
                "PAYMENT_DRIVER": self.payment_driver,
                "KYC_DRIVER": self.kyc_driver,
                "VIN_DRIVER": self.vin_driver,
                "SOCIAL_DRIVER": self.social_driver,
            }.items()
            if value == "mock"
        ]
        if self.storage_driver == "local":
            mocks.append("STORAGE_DRIVER")
        if mocks:
            raise ValueError(f"Mock drivers are not allowed in production: {', '.join(mocks)}")
        if self.kyc_driver == "youverify" and "sandbox" in self.youverify_base_url:
            raise ValueError("YOUVERIFY_BASE_URL points at the sandbox; use the live address")
        if self.jwt_secret.startswith("dev-only"):
            raise ValueError("JWT_SECRET must be set to a strong random value in production")
        if "*" in self.cors_origin_list:
            raise ValueError("CORS_ORIGINS must list explicit origins in production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance. Tests clear the cache after changing env vars."""
    return Settings()
