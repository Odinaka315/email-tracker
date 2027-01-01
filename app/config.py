import json
import os
from typing import List, Optional, Union
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Email Open Alert API"
    API_V1_STR: str = "/api/v1"
    DEBUG: bool = False
    HOST: str = "0.0.0.0"
    PORT: int = int(os.environ.get("PORT", 8000))
    # Public URL used in pixel and click links. Render sets RENDER_EXTERNAL_URL itself.
    BASE_URL: Optional[str] = None
    RENDER_EXTERNAL_URL: Optional[str] = None

    # Shared secret for the private endpoints. Unset = no authentication.
    API_KEY: Optional[str] = None

    # CORS
    BACKEND_CORS_ORIGINS: Union[List[str], str] = ["*"]

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, str) and v.startswith("["):
            return json.loads(v)
        elif isinstance(v, list):
            return v
        return ["*"]

    # Database — no default so the app fails fast if DATABASE_URL is missing
    DATABASE_URL: str

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def assemble_db_url(cls, v: str) -> str:
        if not v:
            raise ValueError(
                "DATABASE_URL must be set. "
                "Set it in .env (local) or as an environment variable (production)."
            )
        # Fix dialect prefix for async support
        if v.startswith("postgres://"):
            v = v.replace("postgres://", "postgresql+asyncpg://", 1)
        elif v.startswith("postgresql://"):
            v = v.replace("postgresql://", "postgresql+asyncpg://", 1)
        # asyncpg rejects these libpq parameters. SSL is set in connect_args instead.
        if v.startswith("postgresql+asyncpg://"):
            parts = urlsplit(v)
            query = [
                (key, value)
                for key, value in parse_qsl(parts.query, keep_blank_values=True)
                if key not in ("ssl", "sslmode", "channel_binding")
            ]
            v = urlunsplit(parts._replace(query=urlencode(query)))
        return v

    # Set DB_SSL False for a local Postgres without TLS.
    DB_SSL: bool = True
    # Verify the database server's certificate. Set False only for a self-signed one.
    DB_SSL_VERIFY: bool = True

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_ENABLED: bool = False

    # Alert Behavior
    ALERT_ON_FIRST_OPEN_ONLY: bool = False

    # Email Sending
    BREVO_API_KEY: Optional[str] = None
    # Default "from" address. Must be a verified sender in Brevo.
    SENDER_EMAIL: Optional[str] = None
    MAX_ATTACHMENT_BYTES: int = 10 * 1024 * 1024

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
