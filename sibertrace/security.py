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


def _origin_tuple(url: str) -> tuple[str, str, int] | None:
    # urlsplit strips some control characters; reject them before parsing.
    if any(ord(char) <= 32 or ord(char) == 127 or char == "\\" for char in url):
        return None
    try:
        parsed = urlsplit(url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.netloc.endswith(":")):
            return None
        port = parsed.port
        return (parsed.scheme, parsed.hostname,
                port if port is not None else (443 if parsed.scheme == "https" else 80))
    except ValueError:
        return None


def same_origin(request: Request) -> bool:
    """CSRF: untuk metode yang mengubah data, Origin/Referer harus same-origin."""
    origin = request.headers.get("origin") or request.headers.get("referer")
    host = request.headers.get("host", "")
    if not origin or not host or any(char in host for char in "/?#\\"):
        return False
    source = _origin_tuple(origin)
    target = _origin_tuple(f"{request.url.scheme}://{host}")
    return source is not None and target is not None and source == target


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
