from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "dev"
    secret_key: str = "change-me-in-prod-32-bytes-minimum!!"
    access_token_minutes: int = 480
    database_url: str = "sqlite:///./qps.db"
    rate_limit_per_minute: int = 120
    log_level: str = "INFO"

settings = Settings()

