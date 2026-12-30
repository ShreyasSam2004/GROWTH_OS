"""Runtime settings. Secrets are only ever read server-side."""
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-secret-change-me-dev-only-secret"
DEV_ENCRYPTION_KEY = "ZGV2LW9ubHktZW5jcnlwdGlvbi1rZXktMzItYnl0ZXM="


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../../.env"), extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://growthos:growthos@localhost:55432/growthos"
    redis_url: str = "redis://localhost:56379/0"
    db_app_role: str = "growthos_app"
    db_pool_size: int = 10

    public_web_url: str = "http://localhost:3100"
    public_api_url: str = "http://localhost:3100/api"

    # Auth: "local" keeps users in this database; "supabase" delegates to Supabase Auth.
    auth_mode: Literal["local", "supabase"] = "local"
    session_secret: str = DEV_SECRET
    session_hours: int = 12
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_jwt_secret: str = ""  # only for projects still using a shared HS256 secret

    # Comma-separated Fernet keys: first encrypts, all decrypt (supports rotation).
    credential_encryption_keys: str = DEV_ENCRYPTION_KEY

    llm_provider: Literal["auto", "anthropic", "simulated"] = "auto"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-6"
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    anthropic_input_usd_per_mtok: float = 4.0
    anthropic_output_usd_per_mtok: float = 20.0
    anthropic_cache_read_usd_per_mtok: float = 0.20
    usd_to_inr: float = 88.0
    google_image_model: str = "gemini-nano-banana-3"
    google_video_model: str = "gemini-omni-1.2-flash"
    google_image_usd: float = 0.0504  # one 2K picture
    google_video_usd_per_second: float = 0.07  # at 720p
    voyage_api_key: str = ""

    agent_max_iterations: int = 40
    agent_max_tokens_per_run: int = 600_000
    agent_stall_seconds: int = 300

    # The platform's own Meta app: its id and secret let owners connect with Facebook Login, and the secret also
    # verifies webhooks. They belong to the server, not to a tenant.
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_verify_token: str = ""
    meta_graph_version: str = "v27.0"
    google_ads_version: str = "v26"
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    email_webhook_secret: str = ""

    rate_limit_enabled: bool = True
    trusted_proxies: int = 1  # reverse proxies in front that set X-Forwarded-For. The web app is not one: it passes the header on
    run_jobs_inline: bool = False  # tests: execute jobs in-process instead of through Celery

    @model_validator(mode="after")
    def _refuse_dev_secrets_in_production(self) -> "Settings":
        if self.environment == "production":
            if self.session_secret == DEV_SECRET or len(self.session_secret) < 32:
                raise ValueError("SESSION_SECRET must be set to a random value of 32+ characters")
            if self.credential_encryption_keys == DEV_ENCRYPTION_KEY:
                raise ValueError("CREDENTIAL_ENCRYPTION_KEYS must be set in production")
        if self.auth_mode == "supabase" and not (self.supabase_url and self.supabase_publishable_key):
            raise ValueError("AUTH_MODE=supabase needs SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
