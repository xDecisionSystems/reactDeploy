from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .database import SessionLocal
from .models import BuildJob, Project, utcnow
from .security import decrypt_secret

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
RESERVED_SLUGS = {
    "api",
    "admin",
    "app",
    "assets",
    "health",
    "login",
    "logout",
    "projects",
    "static",
}


class BuildFailure(RuntimeError):
    pass


def normalize_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if not slug or len(slug) > 80 or not SLUG_PATTERN.fullmatch(slug):
        raise ValueError("Project name cannot produce a valid URL slug")
    if slug in RESERVED_SLUGS:
        raise ValueError(f"'{slug}' is a reserved path")
    return slug


def safe_relative_path(value: str) -> Path:
    normalized = value.replace("\\", "/")
    pure = PurePosixPath(normalized)
    if (
        not normalized
        or pure.is_absolute()
        or ".." in pure.parts
        or "\x00" in normalized
        or pure.parts[0] in {"", "."}
    ):
        raise BuildFailure(f"Unsafe upload path: {value!r}")
    return Path(*pure.parts)


def _single_content_root(path: Path, marker: str) -> Path:
    if (path / marker).exists():
        return path
    entries = [entry for entry in path.iterdir() if entry.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir() and (entries[0] / marker).exists():
        return entries[0]
    return path


async def save_uploaded_input(
    files: list[UploadFile],
    job_id: str,
    settings: Settings,
) -> Path:
    if not files:
        raise HTTPException(status_code=422, detail="At least one uploaded file is required")
    destination = settings.uploads_dir / job_id
    destination.mkdir(parents=True, exist_ok=False)
    total = 0
    file_count = 0

    try:
        if len(files) == 1 and (files[0].filename or "").lower().endswith(".zip"):
            archive_path = destination / "upload.zip"
            with archive_path.open("wb") as output:
                while chunk := await files[0].read(1024 * 1024):
                    total += len(chunk)
                    if total > settings.max_upload_bytes:
                        raise BuildFailure("Upload exceeds the configured size limit")
                    output.write(chunk)
            extracted = destination / "content"
            extracted.mkdir()
            _extract_zip_safely(archive_path, extracted, settings)
            archive_path.unlink()
            return extracted

        content = destination / "content"
        content.mkdir()
        for upload in files:
            file_count += 1
            if file_count > settings.max_upload_files:
                raise BuildFailure("Upload exceeds the configured file-count limit")
            relative = safe_relative_path(upload.filename or f"file-{file_count}")
            target = content / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("wb") as output:
                while chunk := await upload.read(1024 * 1024):
                    total += len(chunk)
                    if total > settings.max_upload_bytes:
                        raise BuildFailure("Upload exceeds the configured size limit")
                    output.write(chunk)
        return content
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    finally:
        for upload in files:
            await upload.close()


def _extract_zip_safely(archive_path: Path, destination: Path, settings: Settings) -> None:
    total = 0
    with zipfile.ZipFile(archive_path) as archive:
        members = archive.infolist()
        if len(members) > settings.max_upload_files:
            raise BuildFailure("Archive exceeds the configured file-count limit")
        for member in members:
            relative = safe_relative_path(member.filename.rstrip("/"))
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise BuildFailure("Archive contains a symbolic link")
            total += member.file_size
            if total > settings.max_upload_bytes:
                raise BuildFailure("Extracted archive exceeds the configured size limit")
            target = destination / relative
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)


def validate_git_url(repo_url: str, settings: Settings) -> None:
    if re.fullmatch(r"git@([A-Za-z0-9.-]+):[A-Za-z0-9_.\-/]+(?:\.git)?", repo_url):
        host = repo_url.split("@", 1)[1].split(":", 1)[0].lower()
    else:
        parsed = urllib.parse.urlparse(repo_url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("Git URL must use HTTPS or the git@host:owner/repo SSH form")
        if parsed.username or parsed.password or parsed.port:
            raise ValueError("Git URL must not embed credentials or a custom port")
        host = parsed.hostname.lower()
    if host not in {item.lower() for item in settings.allowed_git_hosts}:
        raise ValueError(f"Git host '{host}' is not allowed")


def directory_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


class AssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.assets: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "script" and values.get("src"):
            self.assets.append(("js", values["src"] or ""))
        elif tag == "link" and values.get("href"):
            rel = (values.get("rel") or "").lower()
            if "stylesheet" in rel or (values.get("href") or "").endswith(".css"):
                self.assets.append(("css", values["href"] or ""))


def validate_static_artifact(artifact: Path, slug: str) -> list[str]:
    artifact = _single_content_root(artifact, "index.html")
    index_path = artifact / "index.html"
    if not index_path.is_file():
        raise BuildFailure("Static output does not contain index.html")
    parser = AssetParser()
    parser.feed(index_path.read_text(encoding="utf-8", errors="replace"))
    validated: list[str] = []
    prefix = f"/{slug}/"
    for kind, reference in parser.assets:
        parsed = urllib.parse.urlparse(reference)
        if (
            parsed.scheme
            or parsed.netloc
            or reference.startswith("//")
            or reference.startswith("data:")
        ):
            continue
        clean = urllib.parse.unquote(parsed.path)
        if clean.startswith("/"):
            if not clean.startswith(prefix):
                raise BuildFailure(
                    f"Asset {reference!r} is root-relative and does not use {prefix!r}"
                )
            clean = clean[len(prefix) :]
        candidate = (artifact / clean).resolve()
        if not candidate.is_relative_to(artifact.resolve()) or not candidate.is_file():
            raise BuildFailure(f"Referenced {kind.upper()} asset is missing: {reference}")
        validated.append(reference)
    return validated


def _append_log(db: Session, job: BuildJob, message: str) -> None:
    job.log_text = f"{job.log_text}{message.rstrip()}\n"
    db.commit()


def _build_environment() -> dict[str, str]:
    allowed = {
        "HOME",
        "LANG",
        "LC_ALL",
        "LOGNAME",
        "PATH",
        "SHELL",
        "TMPDIR",
        "USER",
    }
    return {key: value for key, value in os.environ.items() if key in allowed}


def _run_command(
    db: Session,
    job: BuildJob,
    command: str,
    cwd: Path,
    settings: Settings,
    env: dict[str, str] | None = None,
) -> None:
    _append_log(db, job, f"$ {command}")
    merged_env = _build_environment()
    merged_env.update(env or {})
    try:
        completed = subprocess.run(
            ["/bin/bash", "-lc", command],
            cwd=cwd,
            env=merged_env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=settings.build_timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or ""
        if output:
            _append_log(db, job, str(output))
        raise BuildFailure(
            f"Command timed out after {settings.build_timeout_seconds} seconds"
        ) from exc
    if completed.stdout:
        _append_log(db, job, completed.stdout)
    if completed.returncode:
        raise BuildFailure(f"Command failed with exit code {completed.returncode}: {command}")


def _detect_commands(source: Path, project: Project) -> tuple[str, str]:
    package_path = source / "package.json"
    if not package_path.is_file():
        raise BuildFailure("Source project does not contain package.json")
    package = json.loads(package_path.read_text())
    dependencies = {
        **package.get("dependencies", {}),
        **package.get("devDependencies", {}),
    }
    if project.install_command:
        install = project.install_command
    elif (source / "pnpm-lock.yaml").exists():
        install = "corepack enable && pnpm install --frozen-lockfile"
    elif (source / "yarn.lock").exists():
        install = "corepack enable && yarn install --immutable"
    elif (source / "package-lock.json").exists():
        install = "npm ci"
    else:
        install = "npm install"

    if project.build_command:
        build = project.build_command
    elif "vite" in dependencies:
        build = f"npm run build -- --base=/{project.slug}/"
        if (source / "pnpm-lock.yaml").exists():
            build = f"pnpm run build -- --base=/{project.slug}/"
        elif (source / "yarn.lock").exists():
            build = f"yarn build --base=/{project.slug}/"
    elif "react-scripts" in dependencies:
        build = "npm run build"
    else:
        build = "npm run build"
    return install, build


def _clone_repository(
    db: Session,
    job: BuildJob,
    project: Project,
    destination: Path,
    settings: Settings,
) -> str:
    if not project.repo_url:
        raise BuildFailure("Git project does not have a repository URL")
    validate_git_url(project.repo_url, settings)
    token = decrypt_secret(project.encrypted_repo_token)
    env = _build_environment()
    askpass_path: Path | None = None
    if token:
        fd, askpass_name = tempfile.mkstemp(prefix="reactdeploy-askpass-")
        askpass_path = Path(askpass_name)
        os.fchmod(fd, 0o700)
        with os.fdopen(fd, "w") as askpass:
            askpass.write(
                "#!/bin/sh\n"
                'case "$1" in\n'
                '  *Username*) printf "%s\\n" "x-access-token" ;;\n'
                '  *) printf "%s\\n" "$REACTDEPLOY_GIT_TOKEN" ;;\n'
                "esac\n"
            )
        env.update(
            {
                "GIT_ASKPASS": str(askpass_path),
                "GIT_TERMINAL_PROMPT": "0",
                "REACTDEPLOY_GIT_TOKEN": token,
            }
        )
    try:
        _append_log(db, job, f"Cloning {project.repo_url} branch {project.repo_branch}")
        completed = subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--branch",
                project.repo_branch,
                "--",
                project.repo_url,
                str(destination),
            ],
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=settings.build_timeout_seconds,
            check=False,
        )
        if completed.stdout:
            _append_log(db, job, completed.stdout)
        if completed.returncode:
            raise BuildFailure("Git clone failed")
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=destination,
            text=True,
            capture_output=True,
            check=True,
        ).stdout.strip()
        return commit
    finally:
        if askpass_path:
            askpass_path.unlink(missing_ok=True)


def _verify_live_route(settings: Settings, project: Project, references: list[str]) -> None:
    if not settings.external_url:
        return
    base_url = f"{settings.external_url}/{project.slug}/"
    try:
        with urllib.request.urlopen(base_url, timeout=15) as response:
            content_type = response.headers.get("Content-Type", "")
            if response.status != 200 or "text/html" not in content_type:
                raise BuildFailure("Live project route did not return HTML")
        for reference in references[:4]:
            target = urllib.parse.urljoin(base_url, reference)
            with urllib.request.urlopen(target, timeout=15) as response:
                if response.status != 200:
                    raise BuildFailure(f"Live asset returned HTTP {response.status}: {reference}")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise BuildFailure(f"Live route health check failed: {exc}") from exc


def process_job(job_id: str, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    with SessionLocal() as db:
        job = db.get(BuildJob, job_id)
        if not job or job.status not in {"queued", "building"}:
            return
        project = db.get(Project, job.project_id)
        if not project:
            job.status = "failed"
            job.error = "Project no longer exists"
            job.completed_at = utcnow()
            db.commit()
            return

        job.status = "building"
        job.started_at = utcnow()
        project.status = "building"
        db.commit()

        work = settings.work_dir / job.id
        project_root = settings.projects_dir / project.id
        staging = project_root / f"staging-{job.id}"
        current = project_root / "current"
        previous = project_root / f"previous-{job.id}"
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)
        work.mkdir(parents=True)
        project_root.mkdir(parents=True, exist_ok=True)

        promoted = False
        try:
            source = work / "source"
            if project.source_type == "git":
                job.source_commit = _clone_repository(db, job, project, source, settings)
                project.last_commit = job.source_commit
                content = source
            else:
                if not job.input_path:
                    raise BuildFailure("Build job does not have uploaded input")
                input_path = Path(job.input_path)
                if not input_path.is_dir():
                    raise BuildFailure("Uploaded input is no longer available")
                shutil.copytree(input_path, source)
                content = source

            if project.source_type == "upload-prebuilt":
                artifact = _single_content_root(content, "index.html")
            else:
                source = _single_content_root(content, "package.json")
                install_command, build_command = _detect_commands(source, project)
                build_env = {
                    "BASE_URL": f"/{project.slug}/",
                    "PUBLIC_URL": f"/{project.slug}",
                    "CI": "true",
                    "NODE_ENV": "production",
                }
                _run_command(db, job, install_command, source, settings, build_env)
                _run_command(db, job, build_command, source, settings, build_env)
                artifact = (source / project.output_dir).resolve()
                if not artifact.is_relative_to(source.resolve()):
                    raise BuildFailure("Build output directory escapes the project workspace")
                if not artifact.is_dir():
                    raise BuildFailure(
                        f"Build output directory was not created: {project.output_dir}"
                    )

            references = validate_static_artifact(artifact, project.slug)
            artifact_bytes = directory_size(artifact)
            current_bytes = project.current_artifact_bytes if current.exists() else 0
            combined_bytes = artifact_bytes + current_bytes
            if combined_bytes > project.quota_bytes:
                raise BuildFailure(
                    f"Project quota exceeded: current plus staged artifacts use "
                    f"{combined_bytes} bytes of {project.quota_bytes}"
                )
            shutil.copytree(artifact, staging)

            # Promote before the live check because the preview route only ever serves
            # `current`, so there is no way to fetch the staged copy through the real
            # base-path prefix without swapping it in first. The window this opens is
            # closed immediately: status is NOT committed as "active" until the live
            # check below passes, and any failure rolls the swap back right away.
            if current.exists():
                current.rename(previous)
            staging.rename(current)
            promoted = True

            _verify_live_route(settings, project, references)

            project.current_artifact_bytes = artifact_bytes
            project.current_job_id = job.id
            project.status = "active"
            shutil.rmtree(previous, ignore_errors=True)
            job.status = "succeeded"
            job.artifact_bytes = artifact_bytes
            job.completed_at = utcnow()
            _append_log(db, job, f"Published https path /{project.slug}/ ({artifact_bytes} bytes)")
            db.commit()
        except Exception as exc:
            if promoted:
                shutil.rmtree(current, ignore_errors=True)
                if previous.exists():
                    previous.rename(current)
            project.status = "active" if current.exists() else "failed"
            job.status = "failed"
            job.error = str(exc)
            job.completed_at = utcnow()
            _append_log(db, job, f"ERROR: {exc}")
            db.commit()
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            shutil.rmtree(previous, ignore_errors=True)
            shutil.rmtree(work, ignore_errors=True)
            if job.input_path:
                upload_root = Path(job.input_path).parent
                shutil.rmtree(upload_root, ignore_errors=True)


def claim_next_job(db: Session) -> BuildJob | None:
    job = db.scalar(
        select(BuildJob)
        .where(BuildJob.status == "queued")
        .order_by(BuildJob.queued_at)
        .with_for_update(skip_locked=True)
    )
    if job:
        job.status = "building"
        db.commit()
        db.refresh(job)
    return job


def content_type_for(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"
