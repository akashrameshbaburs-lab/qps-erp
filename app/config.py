from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "QPS ERP"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://qps:qps@localhost:5432/qps"
    jwt_secret: str = "dev-only-change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 240
    rate_limit_burst: int = 120
    log_level: str = "INFO"
    seed_admin_email: str = "admin@qps.local"
    seed_admin_password: str = "AdminPass123!"


@lru_cache
def get_settings() -> Settings:
    return Settings()
