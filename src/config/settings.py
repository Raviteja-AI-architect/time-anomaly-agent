from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = "postgresql+asyncpg://taa_app:taa_app@localhost:5432/time_anomaly"
    DATABASE_ADMIN_URL: str = "postgresql+asyncpg://taa:taa@localhost:5432/time_anomaly"
    ANTHROPIC_API_KEY: str = ""
    LOG_LEVEL: str = "INFO"
    ENVIRONMENT: str = "local"

    # Bullhorn ATS BH1
    BULLHORN_CLIENT_ID: str = ""
    BULLHORN_CLIENT_SECRET: str = ""
    BULLHORN_API_USER: str = ""
    BULLHORN_API_PASSWORD: str = ""
    BULLHORN_AUTH_URL: str = "https://auth.bullhornstaffing.com/oauth/authorize"
    BULLHORN_TOKEN_URL: str = "https://auth.bullhornstaffing.com/oauth/token"
    BULLHORN_REST_LOGIN_URL: str = "https://rest.bullhornstaffing.com/rest-services/login"
    # Fernet KEK for encrypting per-tenant Bullhorn OAuth tokens at rest
    BULLHORN_CREDS_KEK: str = ""           # required in non-local envs
    BULLHORN_CREDS_KEK_PREVIOUS: str = ""  # optional; used during KEK rotation


settings = Settings()
