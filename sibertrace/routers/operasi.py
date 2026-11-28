"""Router Operasi: satu pusat kendali untuk seluruh modul."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .. import operasi
from ..deps import get_db
from ..models import User
from ..security import require_perm

router = APIRouter(prefix="/api/operasi")

def _error(exc: Exception) -> HTTPException:
    return HTTPException(400, str(exc))

@router.get("")
def daftar(db: Session = Depends(get_db),
           user: User = Depends(require_perm("operasi:read"))):
    return {"items": operasi.list_runs(db)}

@router.post("")
def buat(payload: dict, request: Request, db: Session = Depends(get_db),
         user: User = Depends(require_perm("operasi:manage"))):
    try:
        op = operasi.create(db, payload, request.app.state.settings, user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    return operasi.serialize(op)

@router.get("/{operation_id}")
def detail(operation_id: int, db: Session = Depends(get_db),
           user: User = Depends(require_perm("operasi:read"))):
    try:
        return operasi.detail(db, operation_id)
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc

@router.post("/{operation_id}/siklus")
def siklus(operation_id: int, payload: dict | None, request: Request,
           db: Session = Depends(get_db),
           user: User = Depends(require_perm("operasi:manage"))):
    cycles = (payload or {}).get("siklus", 1)
    if type(cycles) is not int or not 1 <= cycles <= 10:
        raise HTTPException(400, "siklus harus 1..10")
    try:
        for _ in range(cycles):
            hasil = operasi.run_cycle(db, request.app.state.settings,
                                      operation_id, user_id=user.id)
            if hasil["operation"]["status"] != "berjalan":
                break
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    return hasil

@router.post("/{operation_id}/status")
def status(operation_id: int, payload: dict, db: Session = Depends(get_db),
           user: User = Depends(require_perm("operasi:manage"))):
    try:
        return operasi.set_status(db, operation_id,
                                  str(payload.get("status", "")),
                                  user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
