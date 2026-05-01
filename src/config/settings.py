from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = "postgresql+asyncpg://taa_app:taa_app@localhost:5432/time_anomaly"
    DATABASE_ADMIN_URL: str = "postgresql+asyncpg://taa:taa@localhost:5432/time_anomaly"
    ANTHROPIC_API_KEY: str = ""
    LOG_LEVEL: str = "INFO"
    ENVIRONMENT: str = "local"


settings = Settings()
