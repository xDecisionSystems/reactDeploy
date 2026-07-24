from __future__ import annotations

import hashlib
import hmac
import secrets
import shutil
import threading
import time
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .audit import audit
from .builds import (
    BuildFailure,
    normalize_slug,
    save_uploaded_input,
    validate_git_url,
)
from .config import Settings, get_settings
from .database import get_db
from .models import AuthSession, BuildJob, Project, User, utcnow
from .schemas import (
    DeleteRequest,
    JobOut,
    LoginRequest,
    ProjectOut,
    ProjectPatch,
    SessionOut,
)
from .security import (
    cleanup_sessions,
    create_session,
    decrypt_secret,
    encrypt_secret,
    get_auth_session,
    require_csrf_user,
    require_user,
    verify_password,
)

router = APIRouter(prefix="/api")
login_attempts: dict[str, list[float]] = {}
login_attempts_lock = threading.Lock()
LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_FAILURES = 5


def check_login_rate_limit(key: str) -> None:
    cutoff = time.monotonic() - LOGIN_WINDOW_SECONDS
    with login_attempts_lock:
        recent = [attempt for attempt in login_attempts.get(key, []) if attempt >= cutoff]
        login_attempts[key] = recent
        if len(recent) >= LOGIN_MAX_FAILURES:
            raise HTTPException(status_code=429, detail="Too many login attempts; try again later")


def record_login_failure(key: str) -> None:
    with login_attempts_lock:
        login_attempts.setdefault(key, []).append(time.monotonic())


def clear_login_failures(key: str) -> None:
    with login_attempts_lock:
        login_attempts.pop(key, None)


def project_out(
    project: Project,
    settings: Settings,
    webhook_secret: str | None = None,
) -> ProjectOut:
    value = ProjectOut.model_validate(project)
    value.public_url = f"{settings.external_url}/{project.slug}/"
    value.webhook_secret = webhook_secret
    return value


def get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def ensure_no_active_job(db: Session, project_id: str) -> None:
    active = db.scalar(
        select(BuildJob).where(
            BuildJob.project_id == project_id,
            BuildJob.status.in_(("queued", "building")),
        )
    )
    if active:
        raise HTTPException(status_code=409, detail="This project already has a queued build")


@router.post("/auth/login", response_model=SessionOut)
def login(
    payload: LoginRequest,
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SessionOut:
    username = payload.username.strip().lower()
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{username}"
    check_login_rate_limit(rate_key)
    user = db.scalar(select(User).where(User.username == username))
    if not user or user.disabled or not verify_password(payload.password, user.password_hash):
        record_login_failure(rate_key)
        audit(db, "login", "user", user.id if user else None, result="failure")
        raise HTTPException(status_code=401, detail="Invalid username or password")
    clear_login_failures(rate_key)
    cleanup_sessions(db)
    raw_token, auth_session = create_session(db, user, settings)
    user.last_login_at = utcnow()
    db.commit()
    response.set_cookie(
        settings.cookie_name,
        raw_token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )
    audit(db, "login", "user", user.id, user)
    return SessionOut(user=user, csrf_token=auth_session.csrf_token)


@router.get("/auth/session", response_model=SessionOut)
def current_session(auth_session: AuthSession = Depends(get_auth_session)) -> SessionOut:
    return SessionOut(user=auth_session.user, csrf_token=auth_session.csrf_token)


@router.post("/auth/logout", status_code=204)
def logout(
    response: Response,
    auth_session: AuthSession = Depends(get_auth_session),
    user: User = Depends(require_csrf_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    audit(db, "logout", "user", user.id, user)
    db.delete(auth_session)
    db.commit()
    response.delete_cookie(settings.cookie_name, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(
    _: User = Depends(require_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[ProjectOut]:
    projects = db.scalars(select(Project).order_by(Project.updated_at.desc())).all()
    return [project_out(project, settings) for project in projects]


@router.post("/projects", response_model=ProjectOut, status_code=201)
async def create_project(
    name: str = Form(...),
    source_type: str = Form(...),
    repo_url: str | None = Form(None),
    repo_branch: str = Form("main"),
    repo_token: str | None = Form(None),
    webhook_enabled: bool = Form(False),
    install_command: str | None = Form(None),
    build_command: str | None = Form(None),
    output_dir: str = Form("dist"),
    quota_bytes: int | None = Form(None),
    files: list[UploadFile] = File(default=[]),
    user: User = Depends(require_csrf_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProjectOut:
    try:
        slug = normalize_slug(name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if db.scalar(select(Project).where(Project.slug == slug)):
        raise HTTPException(status_code=409, detail="A project with this URL slug already exists")
    if source_type not in {"upload-source", "upload-prebuilt", "git"}:
        raise HTTPException(status_code=422, detail="Unsupported source type")
    if source_type == "git":
        if not repo_url:
            raise HTTPException(status_code=422, detail="Repository URL is required")
        try:
            validate_git_url(repo_url, settings)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    elif not files:
        raise HTTPException(status_code=422, detail="Uploaded files are required")

    requested_quota = quota_bytes or settings.default_project_quota_bytes
    if requested_quota < 10 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="Project quota must be at least 10 MB")

    webhook_secret = secrets.token_urlsafe(36) if source_type == "git" else None
    project = Project(
        name=name.strip(),
        slug=slug,
        source_type=source_type,
        repo_url=repo_url,
        repo_branch=repo_branch or "main",
        encrypted_repo_token=encrypt_secret(repo_token),
        webhook_enabled=webhook_enabled if source_type == "git" else False,
        encrypted_webhook_secret=encrypt_secret(webhook_secret),
        install_command=install_command or None,
        build_command=build_command or None,
        output_dir=output_dir.strip() or "dist",
        quota_bytes=requested_quota,
        created_by=user.id,
    )
    db.add(project)
    db.flush()
    job = BuildJob(project_id=project.id, trigger_type="initial", created_by=user.id)
    db.add(job)
    db.flush()
    try:
        if source_type != "git":
            job.input_path = str(await save_uploaded_input(files, job.id, settings))
        db.commit()
    except (BuildFailure, OSError) as exc:
        db.rollback()
        shutil.rmtree(settings.uploads_dir / job.id, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit(db, "project.create", "project", project.id, user, detail=f"source={source_type}")
    db.refresh(project)
    return project_out(project, settings, webhook_secret if webhook_enabled else None)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: str,
    _: User = Depends(require_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProjectOut:
    return project_out(get_project_or_404(db, project_id), settings)


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def patch_project(
    project_id: str,
    payload: ProjectPatch,
    user: User = Depends(require_csrf_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProjectOut:
    project = get_project_or_404(db, project_id)
    webhook_secret: str | None = None
    changes = payload.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"]:
        project.name = changes["name"].strip()
    if "quota_bytes" in changes and changes["quota_bytes"] is not None:
        if user.role != "administrator":
            raise HTTPException(status_code=403, detail="Only administrators can change quotas")
        if changes["quota_bytes"] < project.current_artifact_bytes:
            raise HTTPException(
                status_code=422,
                detail="Quota cannot be below current artifact size",
            )
    if changes.get("webhook_enabled") and not project.encrypted_webhook_secret:
        webhook_secret = secrets.token_urlsafe(36)
        project.encrypted_webhook_secret = encrypt_secret(webhook_secret)
    for field in (
        "repo_branch",
        "webhook_enabled",
        "install_command",
        "build_command",
        "output_dir",
        "quota_bytes",
    ):
        if field in changes:
            setattr(project, field, changes[field])
    project.updated_at = utcnow()
    db.commit()
    audit(db, "project.update", "project", project.id, user)
    db.refresh(project)
    return project_out(project, settings, webhook_secret)


@router.post("/projects/{project_id}/updates/upload", response_model=JobOut, status_code=202)
async def update_from_upload(
    project_id: str,
    source_type: str = Form(...),
    files: list[UploadFile] = File(...),
    user: User = Depends(require_csrf_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BuildJob:
    project = get_project_or_404(db, project_id)
    ensure_no_active_job(db, project.id)
    if source_type not in {"upload-source", "upload-prebuilt"}:
        raise HTTPException(status_code=422, detail="Upload update must be source or prebuilt")
    job = BuildJob(project_id=project.id, trigger_type="manual-upload", created_by=user.id)
    db.add(job)
    db.flush()
    try:
        job.input_path = str(await save_uploaded_input(files, job.id, settings))
        project.source_type = source_type
        db.commit()
    except (BuildFailure, OSError) as exc:
        db.rollback()
        shutil.rmtree(settings.uploads_dir / job.id, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit(db, "project.update.upload", "project", project.id, user)
    db.refresh(job)
    return job


@router.post("/projects/{project_id}/updates/git", response_model=JobOut, status_code=202)
def update_from_git(
    project_id: str,
    user: User = Depends(require_csrf_user),
    db: Session = Depends(get_db),
) -> BuildJob:
    project = get_project_or_404(db, project_id)
    if project.source_type != "git":
        raise HTTPException(status_code=409, detail="Project is not backed by Git")
    ensure_no_active_job(db, project.id)
    job = BuildJob(project_id=project.id, trigger_type="manual-git", created_by=user.id)
    db.add(job)
    db.commit()
    audit(db, "project.update.git", "project", project.id, user)
    db.refresh(job)
    return job


@router.get("/projects/{project_id}/jobs", response_model=list[JobOut])
def list_jobs(
    project_id: str,
    _: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[BuildJob]:
    get_project_or_404(db, project_id)
    return list(
        db.scalars(
            select(BuildJob)
            .where(BuildJob.project_id == project_id)
            .order_by(BuildJob.queued_at.desc())
        ).all()
    )


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(
    job_id: str,
    _: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> BuildJob:
    job = db.get(BuildJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Build job not found")
    return job


@router.get("/jobs/{job_id}/logs", response_class=PlainTextResponse)
def get_job_logs(
    job_id: str,
    _: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> str:
    job = db.get(BuildJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Build job not found")
    return job.log_text


@router.post("/projects/{project_id}/stop", response_model=ProjectOut)
def stop_project(
    project_id: str,
    user: User = Depends(require_csrf_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProjectOut:
    project = get_project_or_404(db, project_id)
    project.status = "stopped"
    db.commit()
    audit(db, "project.stop", "project", project.id, user)
    return project_out(project, settings)


@router.post("/projects/{project_id}/start", response_model=ProjectOut)
def start_project(
    project_id: str,
    user: User = Depends(require_csrf_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProjectOut:
    project = get_project_or_404(db, project_id)
    current = settings.projects_dir / project.id / "current" / "index.html"
    if not current.is_file():
        raise HTTPException(status_code=409, detail="Project has no successful artifact")
    project.status = "active"
    db.commit()
    audit(db, "project.start", "project", project.id, user)
    return project_out(project, settings)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(
    project_id: str,
    payload: DeleteRequest,
    user: User = Depends(require_csrf_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    project = get_project_or_404(db, project_id)
    if not secrets.compare_digest(payload.confirm_name, project.name):
        raise HTTPException(status_code=422, detail="Project name confirmation does not match")
    jobs = db.scalars(select(BuildJob).where(BuildJob.project_id == project.id)).all()
    for job in jobs:
        if job.status == "queued":
            job.status = "cancelled"
            job.completed_at = utcnow()
        if job.input_path:
            shutil.rmtree(Path(job.input_path).parent, ignore_errors=True)
    audit(db, "project.delete", "project", project.id, user, detail=project.name)
    for job in jobs:
        db.delete(job)
    db.delete(project)
    db.commit()
    shutil.rmtree(settings.projects_dir / project.id, ignore_errors=True)
    return Response(status_code=204)


@router.post("/webhooks/git/{project_id}", response_model=JobOut, status_code=202)
async def git_webhook(
    project_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> BuildJob:
    project = get_project_or_404(db, project_id)
    if project.source_type != "git" or not project.webhook_enabled:
        raise HTTPException(status_code=404, detail="Webhook is not enabled")
    secret = decrypt_secret(project.encrypted_webhook_secret)
    if not secret:
        raise HTTPException(status_code=404, detail="Webhook is not configured")
    body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    event = request.headers.get("X-GitHub-Event")
    if event != "push":
        raise HTTPException(status_code=202, detail="Event ignored")
    payload = await request.json()
    if payload.get("ref") != f"refs/heads/{project.repo_branch}":
        raise HTTPException(status_code=202, detail="Branch ignored")
    ensure_no_active_job(db, project.id)
    job = BuildJob(project_id=project.id, trigger_type="webhook")
    db.add(job)
    db.commit()
    audit(db, "project.update.webhook", "project", project.id)
    db.refresh(job)
    return job


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
