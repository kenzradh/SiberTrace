"""Rekam: audit log append-only + kejadian keamanan (tanpa rahasia)."""
from __future__ import annotations

import json

from sqlalchemy import event
from sqlalchemy.orm import Session

from .models import AuditLog, SecurityEvent


def audit(db: Session, modul: str, aksi: str, subjek: str = "",
          detail: dict | None = None, user_id: int | None = None, ip: str | None = None):
    db.add(AuditLog(user_id=user_id, modul=modul, aksi=aksi, subjek=subjek,
                    detail=json.dumps(detail or {}, ensure_ascii=False, default=str), ip=ip))


def security_event(db: Session, jenis: str, detail: dict | None = None, ip: str | None = None):
    db.add(SecurityEvent(jenis=jenis, detail=json.dumps(detail or {}, ensure_ascii=False, default=str), ip=ip))


def enable_append_only(engine) -> None:
    """Trigger SQLite: audit_logs tidak boleh di-update/delete (append-only)."""

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        try:
            cur.execute(
                "CREATE TRIGGER IF NOT EXISTS audit_no_update "
                "BEFORE UPDATE ON audit_logs BEGIN SELECT RAISE(IGNORE); END"
            )
            # RAISE(IGNORE) pada UPDATE/DELETE membuat operasi diabaikan (append-only).
            cur.execute(
                "CREATE TRIGGER IF NOT EXISTS audit_no_delete "
                "BEFORE DELETE ON audit_logs BEGIN SELECT RAISE(IGNORE); END"
            )
            cur.close()
        except Exception:  # tabel belum ada (sebelum migrasi/create_all)
            cur.close()
