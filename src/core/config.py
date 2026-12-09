from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    app_name: str = "NPL Ticketing API"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/npl_tickets"
    redis_url: str = "redis://localhost:6379/0"
    dynamodb_table_name: str = "NPL_Stadium_Inventory"
    aws_region: str = "ap-south-1"
    jwt_secret_key: str = "change-me-in-production-min-32-chars"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_minutes: int = 7
    allowed_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]


settings = Settings()