from uuid import UUID

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SIA API"
    environment: str = "development"
    database_url: str = "postgresql+asyncpg://sia:local-development-only@localhost:5432/sia"
    redis_url: str = "redis://localhost:6379/0"
    clerk_jwks_url: str = ""
    clerk_issuer: str = ""
    clerk_audience: str = ""
    clerk_secret_key: str = ""
    invitation_expires_days: int = 7
    rate_limit_requests: int = 60
    rate_limit_window_seconds: int = 60
    storage_endpoint: str = ""
    storage_public_endpoint: str = ""
    storage_bucket: str = ""
    storage_access_key: str = ""
    storage_secret_key: str = ""
    storage_region: str = "auto"
    storage_signed_url_seconds: int = 300
    excluded_fixture_project_ids: frozenset[str] = frozenset()

    @field_validator("excluded_fixture_project_ids")
    @classmethod
    def canonical_fixture_ids(cls, value: frozenset[str]) -> frozenset[str]:
        return frozenset(str(UUID(project_id)) for project_id in value)

    model_config = SettingsConfigDict(env_file=".env", env_prefix="SIA_", extra="ignore")


settings = Settings()
