from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .api import router
from .builds import RESERVED_SLUGS
from .config import Settings, get_settings
from .database import create_database, get_db
from .models import Project


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    settings.ensure_directories()
    create_database()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="ReactDeploy",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.include_router(router)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        first_path = next((part for part in request.url.path.split("/") if part), "")
        is_management = not first_path or first_path in RESERVED_SLUGS
        if is_management:
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; connect-src 'self'",
            )
        return response

    @app.get("/{requested_path:path}", include_in_schema=False)
    def serve_frontend_or_preview(
        requested_path: str,
        db: Session = Depends(get_db),
        settings: Settings = Depends(get_settings),
    ):
        parts = [part for part in requested_path.split("/") if part]
        if parts:
            project = db.scalar(select(Project).where(Project.slug == parts[0]))
            if project:
                if project.status == "stopped":
                    return HTMLResponse(
                        """
                        <!doctype html><html><head><title>Preview paused</title>
                        <meta name="viewport" content="width=device-width,initial-scale=1">
                        <style>body{font-family:system-ui;background:#0b1220;color:#e5e7eb;
                        display:grid;place-items:center;min-height:100vh;margin:0}
                        main{max-width:34rem;padding:3rem;text-align:center}h1{color:#a7f3d0}</style>
                        </head><body><main><h1>Preview paused</h1>
                        <p>This ReactDeploy preview is currently stopped.</p></main></body></html>
                        """,
                        status_code=503,
                    )
                artifact = settings.projects_dir / project.id / "current"
                if not artifact.is_dir():
                    raise HTTPException(status_code=404, detail="Preview is not deployed")
                relative = Path(*parts[1:]) if len(parts) > 1 else Path("index.html")
                candidate = (artifact / relative).resolve()
                if not candidate.is_relative_to(artifact.resolve()):
                    raise HTTPException(status_code=404, detail="Not found")
                if candidate.is_file():
                    return FileResponse(candidate)
                return FileResponse(artifact / "index.html", media_type="text/html")

        frontend = settings.frontend_dir.resolve()
        if frontend.is_dir():
            candidate = (frontend / requested_path).resolve()
            if candidate.is_relative_to(frontend) and candidate.is_file():
                return FileResponse(candidate)
            index = frontend / "index.html"
            if index.is_file():
                return FileResponse(index, media_type="text/html")
        return HTMLResponse(
            "<!doctype html><html><body><h1>ReactDeploy</h1>"
            "<p>The management frontend has not been built.</p></body></html>"
        )

    return app


app = create_app()
