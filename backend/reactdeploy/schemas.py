from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    role: str


class SessionOut(BaseModel):
    user: UserOut
    csrf_token: str


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    slug: str
    status: str
    source_type: str
    repo_url: str | None
    repo_branch: str
    webhook_enabled: bool
    output_dir: str
    quota_bytes: int
    current_artifact_bytes: int
    current_job_id: str | None
    last_commit: str | None
    created_at: datetime
    updated_at: datetime
    public_url: str = ""
    webhook_secret: str | None = None


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    trigger_type: str
    status: str
    source_commit: str | None
    error: str | None
    artifact_bytes: int
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class LoginRequest(BaseModel):
    username: str
    password: str


class DeleteRequest(BaseModel):
    confirm_name: str


class ProjectPatch(BaseModel):
    name: str | None = None
    repo_branch: str | None = None
    webhook_enabled: bool | None = None
    install_command: str | None = None
    build_command: str | None = None
    output_dir: str | None = None
    quota_bytes: int | None = None
