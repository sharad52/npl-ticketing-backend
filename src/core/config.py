from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEFAULT_SECRET = "change-me-in-production-min-32-chars"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    app_name: str = "NPL Ticketing API"
    environment: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "INFO"
    sql_echo: bool = False

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/npl_tickets"
    redis_url: str = "redis://localhost:6379/0"

    dynamodb_table_name: str = "NPL_Stadium_Inventory"
    dynamodb_endpoint_url: str | None = None
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_region: str = "ap-south-1"

    jwt_secret_key: str = _INSECURE_DEFAULT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    seat_hold_seconds: int = 300
    idempotency_ttl_seconds: int = 86400

    allowed_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    @model_validator(mode="after")
    def _fail_fast_on_weak_secrets(self) -> "Settings":
        if len(self.jwt_secret_key) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")
        if self.environment in {"staging", "production"} and (
            self.jwt_secret_key == _INSECURE_DEFAULT_SECRET
        ):
            raise ValueError("JWT_SECRET_KEY must be set explicitly outside development.")
        return self


settings = Settings()
