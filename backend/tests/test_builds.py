from __future__ import annotations

import io
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from reactdeploy.builds import BuildFailure, process_job, validate_static_artifact
from reactdeploy.config import get_settings


def prebuilt_zip(slug: str) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(
            "dist/index.html",
            f'<html><head><link rel="stylesheet" href="/{slug}/assets/app.css"></head>'
            f'<body><div id="root"></div><script src="/{slug}/assets/app.js">'
            "</script></body></html>",
        )
        archive.writestr("dist/assets/app.css", "body{color:#123}")
        archive.writestr(
            "dist/assets/app.js", "document.querySelector('#root').textContent='Ready'"
        )
    return output.getvalue()


def test_prebuilt_project_lifecycle(
    authenticated: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = authenticated
    created = client.post(
        "/api/projects",
        headers=headers,
        data={"name": "Sample Preview", "source_type": "upload-prebuilt", "output_dir": "dist"},
        files={"files": ("preview.zip", prebuilt_zip("sample-preview"), "application/zip")},
    )
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["status"] == "queued"

    jobs = client.get(f"/api/projects/{project['id']}/jobs").json()
    process_job(jobs[0]["id"], get_settings())

    deployed = client.get(f"/api/projects/{project['id']}").json()
    assert deployed["status"] == "active"
    preview = client.get("/sample-preview/")
    assert preview.status_code == 200
    assert "sample-preview/assets/app.js" in preview.text
    assert client.get("/sample-preview/assets/app.js").status_code == 200
    assert client.get("/sample-preview/client-side-route").status_code == 200

    stopped = client.post(f"/api/projects/{project['id']}/stop", headers=headers)
    assert stopped.status_code == 200
    assert client.get("/sample-preview/").status_code == 503
    assert client.post(f"/api/projects/{project['id']}/start", headers=headers).status_code == 200

    wrong = client.request(
        "DELETE",
        f"/api/projects/{project['id']}",
        headers=headers,
        json={"confirm_name": "wrong"},
    )
    assert wrong.status_code == 422
    deleted = client.request(
        "DELETE",
        f"/api/projects/{project['id']}",
        headers=headers,
        json={"confirm_name": "Sample Preview"},
    )
    assert deleted.status_code == 204
    assert client.get("/sample-preview/").status_code == 200
    assert "management frontend has not been built" in client.get("/sample-preview/").text


def test_rejects_broken_base_path(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('ok')")
    (tmp_path / "index.html").write_text('<script src="/assets/app.js"></script>')
    with pytest.raises(BuildFailure, match="root-relative"):
        validate_static_artifact(tmp_path, "my-project")


def test_rejects_missing_asset(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text('<script src="/my-project/assets/missing.js"></script>')
    with pytest.raises(BuildFailure, match="missing"):
        validate_static_artifact(tmp_path, "my-project")


def test_failed_live_check_rolls_back_and_never_marks_active(
    authenticated: tuple[TestClient, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A build that fails its post-promotion live health check must restore the
    previously active artifact and must never leave the project status as
    "active" for the broken build, regardless of promotion order."""
    client, headers = authenticated
    created = client.post(
        "/api/projects",
        headers=headers,
        data={"name": "Rollback Demo", "source_type": "upload-prebuilt", "output_dir": "dist"},
        files={"files": ("preview.zip", prebuilt_zip("rollback-demo"), "application/zip")},
    )
    assert created.status_code == 201, created.text
    project = created.json()

    jobs = client.get(f"/api/projects/{project['id']}/jobs").json()
    process_job(jobs[0]["id"], get_settings())
    first = client.get(f"/api/projects/{project['id']}").json()
    assert first["status"] == "active"
    assert client.get("/rollback-demo/").status_code == 200
    original_bytes = first["current_artifact_bytes"]

    updated = client.post(
        f"/api/projects/{project['id']}/updates/upload",
        headers=headers,
        data={"source_type": "upload-prebuilt"},
        files={"files": ("preview.zip", prebuilt_zip("rollback-demo"), "application/zip")},
    )
    assert updated.status_code == 202, updated.text
    second_job_id = updated.json()["id"]

    with patch(
        "reactdeploy.builds._verify_live_route",
        side_effect=BuildFailure("Live route health check failed: simulated outage"),
    ):
        process_job(second_job_id, get_settings())

    failed_job = client.get(f"/api/jobs/{second_job_id}").json()
    assert failed_job["status"] == "failed"
    assert "simulated outage" in failed_job["error"]

    after = client.get(f"/api/projects/{project['id']}").json()
    assert after["status"] == "active"
    assert after["current_job_id"] == jobs[0]["id"]
    assert after["current_artifact_bytes"] == original_bytes
    assert client.get("/rollback-demo/").status_code == 200
