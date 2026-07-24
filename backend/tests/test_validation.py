from __future__ import annotations

import pytest

from reactdeploy.builds import normalize_slug, safe_relative_path, validate_git_url
from reactdeploy.config import get_settings


def test_slug_validation() -> None:
    assert normalize_slug("Design System 2") == "design-system-2"
    with pytest.raises(ValueError, match="reserved"):
        normalize_slug("api")


def test_upload_path_validation() -> None:
    assert str(safe_relative_path("folder/index.html")) == "folder/index.html"
    with pytest.raises(Exception, match="Unsafe"):
        safe_relative_path("../../etc/passwd")
    with pytest.raises(Exception, match="Unsafe"):
        safe_relative_path("/absolute/file")


def test_git_url_allowlist() -> None:
    settings = get_settings()
    validate_git_url("https://github.com/example/project.git", settings)
    validate_git_url("git@github.com:example/project.git", settings)
    with pytest.raises(ValueError):
        validate_git_url("file:///etc/passwd", settings)
    with pytest.raises(ValueError, match="not allowed"):
        validate_git_url("https://127.0.0.1/repository.git", settings)
