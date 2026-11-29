"""Aplikasi FastAPI SiberTrace (modular monolith)."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from . import __version__
from .api import router
from .config import Settings
from .db import make_engine, new_session_factory
from .rekam import enable_append_only
from .routers.ai_providers import router as ai_providers_router
from .routers.lacak import router as lacak_router
from .routers.mata import router as mata_router
from .routers.operasi import router as operasi_router
from .routers.pantau import router as pantau_router
from .routers.rintis import router as rintis_router
from .routers.tilik import router as tilik_router
from .security import COOKIE_NAME, UNSAFE_METHODS, RateLimiter, same_origin, security_headers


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


class CSRFGuard(BaseHTTPMiddleware):
    """Tolak perubahan data lintas-origin (cookie-based)."""

    def __init__(self, app, enforce: bool = True):
        super().__init__(app)
        self.enforce = enforce

    async def dispatch(self, request: Request, call_next):
        if not self.enforce or request.method not in UNSAFE_METHODS:
            return await call_next(request)
        if request.headers.get("Authorization", "").startswith("Bearer "):
            return await call_next(request)
        cookie_auth = COOKIE_NAME in request.cookies
        origin = request.headers.get("origin") or request.headers.get("referer")
        if cookie_auth or origin:
            if not same_origin(request):
                return JSONResponse({"detail": "Permintaan lintas-origin ditolak (CSRF)"},
                                    status_code=403)
        return await call_next(request)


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
            from . import rintis
            from .seed import seed
            recovered = recover_orphans(
                db, heartbeat_dir=Path(settings.data_dir) / "heartbeats",
                lease_s=settings.job_lease_seconds)
            seeded = seed(db, settings) if run_seed else {"status": "lewati"}
            reconciled = rintis.reconcile_sources(db)
            if recovered or reconciled or seeded.get("status") == "diisi":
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
    app.add_middleware(CSRFGuard, enforce=settings.csrf_enforce)
    app.include_router(router)
    app.include_router(ai_providers_router)
    app.include_router(tilik_router)
    app.include_router(rintis_router)
    app.include_router(lacak_router)
    app.include_router(mata_router)
    app.include_router(pantau_router)
    app.include_router(operasi_router)

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "versi": __version__}

    _frontend = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
    if os.path.isdir(_frontend):
        app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")

    return app


app = create_app()
