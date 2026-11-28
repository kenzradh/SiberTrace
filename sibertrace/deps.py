"""Dependency injection: get_db & get_user (dipanggil dari api.py)."""
from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from .models import User


def get_db(request: Request):
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def get_user(request: Request, db: Session = Depends(get_db)) -> User:
    from .security import require_user
    return require_user(db, request)
