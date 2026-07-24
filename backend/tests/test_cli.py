from __future__ import annotations

from sqlalchemy import select

from reactdeploy.cli import prepare_redeploy
from reactdeploy.config import get_settings
from reactdeploy.database import SessionLocal
from reactdeploy.models import BuildJob, Project, User


def test_prepare_redeploy_cancels_jobs_and_restores_project_state(client) -> None:
    settings = get_settings()
    with SessionLocal() as db:
        user = db.scalar(select(User))
        assert user is not None
        active_project = Project(
            name="Existing preview",
            slug="existing-preview",
            status="building",
            source_type="upload-prebuilt",
            quota_bytes=1024,
            created_by=user.id,
        )
        failed_project = Project(
            name="Incomplete preview",
            slug="incomplete-preview",
            status="queued",
            source_type="upload-prebuilt",
            quota_bytes=1024,
            created_by=user.id,
        )
        db.add_all((active_project, failed_project))
        db.flush()
        job = BuildJob(
            project_id=active_project.id,
            trigger_type="upload",
            status="building",
            created_by=user.id,
        )
        db.add(job)
        db.commit()
        active_id = active_project.id
        failed_id = failed_project.id
        job_id = job.id

    artifact = settings.projects_dir / active_id / "current"
    artifact.mkdir(parents=True)
    (artifact / "index.html").write_text("<!doctype html>")

    assert prepare_redeploy() == 0

    with SessionLocal() as db:
        assert db.get(Project, active_id).status == "active"
        assert db.get(Project, failed_id).status == "failed"
        cancelled = db.get(BuildJob, job_id)
        assert cancelled.status == "cancelled"
        assert cancelled.completed_at is not None
        assert cancelled.error == "Cancelled by platform redeploy"
