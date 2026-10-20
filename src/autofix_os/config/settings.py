"""Application configuration via environment variables."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AUTOFIX_", env_file=".env", extra="ignore")

    app_name: str = "AutoFix OS"
    debug: bool = False
    database_url: str = "sqlite:///./autofix.db"
    redis_url: str = "redis://localhost:6379/0"
    workdir_root: str = "./worktrees"
    max_repair_attempts: int = 3
    default_timeout_seconds: int = 300
    log_level: str = "INFO"


settings = Settings()
