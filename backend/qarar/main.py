"""QARAR API application entry point: ``uvicorn qarar.main:app``."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api.routes import router
from .core.config import get_settings
from .core.db import init_engine, session_scope
from .core.errors import install_handlers
from .core import calendar as cal
from .notify import service as notify
from .registry import service as registry
from .scenarios import service as scenarios
from .scheduling import service as scheduling


def bootstrap() -> None:
    init_engine()
    st = get_settings()
    with session_scope() as s:
        registry.seed(s)
        scenarios.seed_library(s)
        year = cal.local_now().year
        for y in (year, year + 1):
            cal.seed_year(s, y)
        if st.auth_mode == "dev":
            notify.seed_dev_users(s)
        scheduling.seed(s)
    if st.scheduler:
        scheduling.start()
    notify.start_sender()


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap()
    yield


def create_app() -> FastAPI:
    st = get_settings()
    app = FastAPI(
        title="QARAR Decision Intelligence Platform API",
        version=__version__,
        summary="Predict. Optimize. Decide. — Operational Research + AI decision intelligence for banking.",
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs",
    )
    app.add_middleware(CORSMiddleware, allow_origins=list(st.cors_origins), allow_methods=["*"], allow_headers=["*"])
    install_handlers(app)
    app.include_router(router)

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist.exists():  # single-container mode: serve the built SPA
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            f = dist / path
            return FileResponse(f if f.is_file() else dist / "index.html")

    return app


app = create_app()
