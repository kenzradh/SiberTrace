"""Aplikasi FastAPI SiberTrace (modular monolith)."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from . import __version__
from .api import router
from .config import Settings
from .db import Base, make_engine, new_session_factory
import os

from fastapi.staticfiles import StaticFiles

from .rekam import enable_append_only
from .security import RateLimiter, security_headers


def _alembic_cfg(settings: Settings) -> Config:
    cfg = Config(os.path.join(os.path.dirname(__file__), "alembic.ini"))
    cfg.set_main_option("script_location",
                        os.path.join(os.path.dirname(__file__), "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{settings.db_path}")
    return cfg


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        resp = await call_next(request)
        security_headers(resp)
        return resp


class RateLimitMW(BaseHTTPMiddleware):
    def __init__(self, app, limiter: RateLimiter):
        super().__init__(app)
        self.limiter = limiter

    async def dispatch(self, request: Request, call_next):
        if request.url.path in ("/api/health", "/healthz"):
            return await call_next(request)
        ip = request.client.host if request.client else "unknown"
        if not self.limiter.allow(ip):
            from .rekam import security_event
            with request.app.state.session_factory() as db:
                security_event(db, "rate_limit", {"path": request.url.path}, ip=ip)
                db.commit()
            from starlette.responses import JSONResponse
            return JSONResponse({"detail": "Terlalu banyak permintaan"}, status_code=429)
        return await call_next(request)


def create_app(settings: Settings | None = None, run_seed: bool = True) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(str(settings.db_path))
    enable_append_only(engine)
    session_factory = new_session_factory(engine)
    limiter = RateLimiter(settings.rate_limit_per_min)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        command.upgrade(_alembic_cfg(settings), "head")
        db = session_factory()
        try:
            from .pipeline import recover_orphans
            from .seed import seed
            recovered = recover_orphans(db)
            seeded = seed(db, settings) if run_seed else {"status": "lewati"}
            if recovered or seeded.get("status") == "diisi":
                db.commit()
        finally:
            db.close()
        from .pipeline import worker_loop
        worker_loop(app)
        yield
        if getattr(app.state, "worker_task", None):
            app.state.worker_task.cancel()

    app = FastAPI(title="SiberTrace API", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.limiter = limiter
    app.add_middleware(RateLimitMW, limiter=limiter)
    app.add_middleware(SecurityHeaders)
    app.include_router(router)

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "versi": __version__}

    _frontend = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
    if os.path.isdir(_frontend):
        app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")

    return app

app = create_app()
