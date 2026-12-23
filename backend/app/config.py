from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: SecretStr
    jwt_secret: SecretStr
    jwt_expiry_minutes: int = Field(default=60, ge=1)
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    scheduler_enabled: bool = False
    scheduler_lock_path: Path = BACKEND_DIR / "backend.scheduler.lock"
    call_provider_mode: Literal["mock", "live"] = "mock"
    ravan_base_url: str = "https://api.ravan.ai"
    ravan_agent_id: str = ""
    ravan_api_key: SecretStr = SecretStr("")
    webhook_shared_secret: SecretStr = SecretStr("")

    @field_validator("database_url")
    @classmethod
    def postgres_only(cls, value: SecretStr) -> SecretStr:
        try:
            valid = make_url(value.get_secret_value()).drivername == "postgresql+psycopg"
        except (ArgumentError, ValueError):
            valid = False
        if not valid:
            raise ValueError("Use a postgresql+psycopg database URL")
        return value

    @field_validator("jwt_secret")
    @classmethod
    def require_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode()) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 bytes")
        return value

