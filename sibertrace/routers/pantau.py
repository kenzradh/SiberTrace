"""Router Pantau: kasus, watchlist, jadwal, notifikasi, dan riwayat."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .. import pantau
from ..deps import get_db
from ..models import User
from ..security import require_perm

router = APIRouter(prefix="/api/pantau")

def _error(exc: Exception) -> HTTPException:
    return HTTPException(400, str(exc))

@router.get("/ringkasan")
def ringkasan(db: Session = Depends(get_db),
              user: User = Depends(require_perm("pantau:read"))):
    return pantau.summary(db)

@router.get("/kasus")
def kasus(status: str | None = None, db: Session = Depends(get_db),
          user: User = Depends(require_perm("pantau:read"))):
    return {"items": pantau.list_cases(db, status=status)}

@router.post("/kasus")
def kasus_create(payload: dict, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("pantau:manage"))):
    try:
        case = pantau.create_case(db, payload, user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    return {"id": case.id, "judul": case.judul, "status": case.status}

@router.post("/kasus/{case_id}/status")
def kasus_status(case_id: int, payload: dict, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("pantau:manage"))):
    try:
        return pantau.set_case_status(db, case_id, str(payload.get("status", "")),
                                      user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc

@router.get("/pantauan")
def pantauan(status: str | None = None, case_id: int | None = None,
             db: Session = Depends(get_db),
             user: User = Depends(require_perm("pantau:read"))):
    return {"items": pantau.list_watches(db, status=status, case_id=case_id)}

@router.post("/pantauan")
def pantauan_create(payload: dict, request: Request,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_perm("pantau:manage"))):
    try:
        watch = pantau.create_watch(db, payload, request.app.state.settings,
                                    user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    return pantau.serialize_watch(db, watch)

@router.get("/pantauan/{watch_id}")
def pantauan_detail(watch_id: int, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("pantau:read"))):
    try:
        return pantau.detail(db, watch_id)
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc

@router.post("/pantauan/{watch_id}/status")
def pantauan_status(watch_id: int, payload: dict, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("pantau:manage"))):
    try:
        return pantau.set_watch_status(db, watch_id,
                                       str(payload.get("status", "")),
                                       user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc

@router.post("/jalankan")
def jalankan(payload: dict | None, request: Request,
             db: Session = Depends(get_db),
             user: User = Depends(require_perm("pantau:manage"))):
    limit = (payload or {}).get("limit", 50)
    if type(limit) is not int or not 1 <= limit <= 500:
        raise HTTPException(400, "limit harus 1..500")
    return pantau.run_due(db, request.app.state.settings, user_id=user.id,
                          limit=limit)

@router.get("/notifikasi")
def notifikasi(status: str | None = None, page: int = 1, per_page: int = 50,
               db: Session = Depends(get_db),
               user: User = Depends(require_perm("pantau:read"))):
    return pantau.notifications(db, status=status, page=page, per_page=per_page)

@router.post("/notifikasi/{notification_id}/baca")
def notifikasi_baca(notification_id: int, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("pantau:manage"))):
    try:
        return pantau.mark_notification(db, notification_id, user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
