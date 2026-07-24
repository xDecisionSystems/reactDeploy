from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="REACTDEPLOY_",
        case_sensitive=False,
        extra="ignore",
    )

    database_url: str = "sqlite:///./reactdeploy.sqlite3"
    secret_key: str = "development-only-change-this-secret-key"
    external_url: str = "http://localhost:8000"
    data_dir: Path = Path("./var")
    frontend_dir: Path = Path("./frontend/dist")
    cookie_name: str = "reactdeploy_session"
    cookie_secure: bool = False
    session_hours: int = 12
    max_upload_bytes: int = 500 * 1024 * 1024
    max_upload_files: int = 20_000
    default_project_quota_bytes: int = 500 * 1024 * 1024
    build_timeout_seconds: int = 900
    worker_poll_seconds: float = 2.0
    allowed_git_hosts: list[str] = Field(
        default_factory=lambda: ["github.com", "gitlab.com", "bitbucket.org"]
    )

    @field_validator("external_url")
    @classmethod
    def normalize_external_url(cls, value: str) -> str:
        return value.rstrip("/")

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def projects_dir(self) -> Path:
        return self.data_dir / "projects"

    def ensure_directories(self) -> None:
        for path in (self.data_dir, self.uploads_dir, self.work_dir, self.projects_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
