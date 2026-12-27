"""Unified Donor Research hub — API and (in production) the built web app."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .config import settings
from .migrate import migrate
from .routers import collect, feedback, feeds, methodology, pipeline, requests, research, workspace
from .process import sync as sync_processes
from .services.research import sweep
from .services.review import accept_waiting

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    migrate()
    sync_processes()
    accept_waiting()
    stop = threading.Event()

    def sweeper():
        while not stop.wait(settings.sweep_seconds):
            try:
                sweep()
            except Exception:  # noqa: BLE001 — the next round tries again
                logging.getLogger("hub.sweep").exception("sweep failed")
    if settings.sweep_seconds:
        threading.Thread(target=sweeper, name="sweep", daemon=True).start()
    yield
    stop.set()
    db.close()


app = FastAPI(title="Unified Donor Research hub", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
for r in (pipeline.router, feeds.router, research.router, collect.router, methodology.router, feedback.router,
          requests.router, workspace.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    with db.tx() as conn:
        conn.execute("select 1")
    return {"ok": True}


@app.get("/api/config")
def public_config():
    """What the web app needs to start MSAL sign-in. No secrets."""
    return {"auth_mode": settings.auth_mode, "tenant_id": settings.entra_tenant_id,
            "client_id": settings.entra_client_id, "api_scope": f"{settings.entra_api_audience}/access_as_user"}


if settings.static_dir and Path(settings.static_dir).is_dir():
    static = Path(settings.static_dir)
    app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = static / path
        return FileResponse(f if path and f.is_file() else static / "index.html")
