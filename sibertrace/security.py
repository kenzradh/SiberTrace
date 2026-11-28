"""Tameng: autentikasi sesi, otorisasi role, rate limit, CSRF, security headers."""
from __future__ import annotations

import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ROLE_PERMS, Session as SessionRow, User, utcnow

COOKIE_NAME = "sibertrace_session"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def verify_session(db: Session, token: str) -> User | None:
    if not token:
        return None
    row = db.get(SessionRow, token)
    if not row:
        return None
    if row.expires_at < utcnow():
        db.delete(row)
        db.commit()
        return None
    return db.get(User, row.user_id)


def require_user(db: Session, request: Request) -> User:
    cookie = request.cookies.get(COOKIE_NAME, "")
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        cookie = auth[7:]
    user = verify_session(db, cookie)
    if not user:
        raise HTTPException(status_code=401, detail="Sesi tidak valid atau kedaluwarsa")
    return user


def _perms_for(user: User) -> set[str]:
    return ROLE_PERMS.get(user.role, set())


def require_perm(perm: str):
    from .deps import get_db

    def dep(request: Request, db: Session = Depends(get_db)) -> User:
        user = require_user(db, request)
        if "*" not in _perms_for(user) and perm not in _perms_for(user):
            raise HTTPException(status_code=403, detail="Akses ditolak untuk role ini")
        return user
    return dep


def same_origin(request: Request) -> bool:
    """CSRF: untuk metode yang mengubah data, Origin/Referer harus same-origin."""
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        return False
    try:
        p = urlsplit(origin)
    except ValueError:
        return False
    host = request.headers.get("host", "")
    return p.netloc == host


class RateLimiter:
    """Fixed window per IP (in-memory). Sufficient untuk satu proses lokal."""

    def __init__(self, per_min: int):
        self.per_min = per_min
        self._hits: dict[str, tuple[int, int]] = {}

    def allow(self, ip: str) -> bool:
        now = utcnow()
        win = int(now.timestamp()) // 60
        row = self._hits.get(ip)
        win_start, count = row if row else (win, 0)
        if win_start < win:
            win_start, count = win, 0
        count += 1
        self._hits[ip] = (win_start, count)
        return count <= self.per_min


def security_headers(resp: Response) -> None:
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'",
    )


def constant_time_ok(a: str, b: str) -> bool:
    return secrets.compare_digest(a, b)


SESSION_TTL = timedelta(hours=12)
