from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import func, select

from .config import get_settings
from .database import SessionLocal, create_database
from .models import BuildJob, Project, User, utcnow
from .security import hash_password


def bootstrap_admin(username: str, password_stdin: bool) -> int:
    create_database()
    username = username.strip().lower()
    if not username:
        print("Username is required", file=sys.stderr)
        return 2
    if password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Administrator password: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Passwords do not match", file=sys.stderr)
            return 2
    try:
        encoded = hash_password(password)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(User)):
            print("Initial administrator already exists", file=sys.stderr)
            return 3
        db.add(User(username=username, password_hash=encoded, role="administrator"))
        db.commit()
    print(f"Created administrator {username}")
    return 0


def prepare_redeploy() -> int:
    """Cancel non-terminal builds before the platform runtime is replaced."""
    create_database()
    settings = get_settings()
    cancelled = 0
    adjusted_projects = 0
    with SessionLocal() as db:
        jobs = db.scalars(select(BuildJob).where(BuildJob.status.in_(("queued", "building")))).all()
        for job in jobs:
            job.status = "cancelled"
            job.error = "Cancelled by platform redeploy"
            job.completed_at = utcnow()
            cancelled += 1
        projects = db.scalars(
            select(Project).where(Project.status.in_(("queued", "building")))
        ).all()
        for project in projects:
            artifact = settings.projects_dir / project.id / "current" / "index.html"
            project.status = "active" if artifact.is_file() else "failed"
            adjusted_projects += 1
        db.commit()
    print(f"Cancelled {cancelled} build job(s); adjusted {adjusted_projects} project(s)")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="reactdeploy")
    subparsers = parser.add_subparsers(dest="command", required=True)
    bootstrap = subparsers.add_parser("bootstrap-admin")
    bootstrap.add_argument("--username", required=True)
    bootstrap.add_argument("--password-stdin", action="store_true")
    subparsers.add_parser("init-db")
    subparsers.add_parser("prepare-redeploy")
    args = parser.parse_args()
    if args.command == "bootstrap-admin":
        raise SystemExit(bootstrap_admin(args.username, args.password_stdin))
    if args.command == "init-db":
        create_database()
        print("Database initialized")
    if args.command == "prepare-redeploy":
        raise SystemExit(prepare_redeploy())


if __name__ == "__main__":
    main()
