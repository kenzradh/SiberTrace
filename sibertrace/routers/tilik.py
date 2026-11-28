"""Router Tilik: deduplikasi, prioritas, antrean, klaim, dan verifikasi resmi."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import tilik, tilik_official
from ..deps import get_db
from ..models import Candidate, TilikRecord, User
from ..security import require_perm

router = APIRouter(prefix="/api/tilik")


def _record(db: Session, candidate_id: int) -> TilikRecord:
    cand = db.get(Candidate, candidate_id)
    if cand is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    return tilik.ensure_record(db, cand)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, tilik.TilikNotAvailable):
        return HTTPException(503, str(exc))
    if isinstance(exc, tilik.TilikConflict):
        return HTTPException(409, str(exc))
    if isinstance(exc, (tilik.TilikIntegrityError, tilik_official.OfficialError,
                        tilik.TilikError)):
        return HTTPException(400, str(exc))
    return HTTPException(400, str(exc))


@router.get("/ringkasan")
def ringkasan(db: Session = Depends(get_db),
              user: User = Depends(require_perm("tilik:read"))):
    hasil = tilik.pantau_ringkasan(db)
    db.commit()  # rintis_sync di dalam ringkasan membuat rekaman yang hilang
    return hasil


@router.get("/records")
def records(antrean: str | None = None, status: str | None = None,
            q: str | None = None, page: int = 1, per_page: int = 25,
            db: Session = Depends(get_db),
            user: User = Depends(require_perm("tilik:read"))):
    hasil = tilik.list_records(db, antrean=antrean, status=status, q=q,
                               page=page, per_page=per_page)
    db.commit()
    return hasil

@router.get("/records/{candidate_id}")
def record_detail(candidate_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_perm("tilik:read"))):
    rec = _record(db, candidate_id)
    db.commit()
    return {"record": tilik.serialize_record(db, rec),
            "riwayat": tilik.lacak_riwayat(db, rec),
            "resmi": tilik_official.availability(db, request.app.state.settings)}


@router.get("/records/{candidate_id}/riwayat")
def record_history(candidate_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_perm("tilik:read"))):
    rec = _record(db, candidate_id)
    db.commit()
    return tilik.lacak_riwayat(db, rec)


@router.post("/rintis")
def rintis(db: Session = Depends(get_db),
           user: User = Depends(require_perm("tilik:manage"))):
    dibuat = tilik.rintis_sync(db, user_id=user.id)
    db.commit()
    return {"dibuat": dibuat}


@router.post("/records/{candidate_id}/periksa")
def periksa(candidate_id: int, db: Session = Depends(get_db),
            user: User = Depends(require_perm("tilik:manage"))):
    cand = db.get(Candidate, candidate_id)
    if cand is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    try:
        hasil = tilik.check_duplicates(db, cand, user_id=user.id)
    except Exception as exc:  # noqa: BLE001 - dipetakan ke HTTP yang aman
        db.rollback()
        raise _error(exc) from exc
    db.commit()
    return hasil


@router.post("/records/{candidate_id}/antrean")
def antrean(candidate_id: int, payload: dict, request: Request,
            db: Session = Depends(get_db),
            user: User = Depends(require_perm("tilik:manage"))):
    rec = _record(db, candidate_id)
    try:
        hasil = tilik.set_queue(db, rec, payload.get("antrean"), user.id,
                                profile=request.app.state.settings.profile)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    db.commit()
    return hasil


@router.post("/records/{candidate_id}/klaim")
def klaim(candidate_id: int, request: Request, db: Session = Depends(get_db),
          user: User = Depends(require_perm("tilik:manage"))):
    rec = _record(db, candidate_id)
    try:
        tilik.claim_submission(db, rec, user.id,
                               profile=request.app.state.settings.profile)
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    return tilik.serialize_record(db, rec)


@router.post("/records/{candidate_id}/lepas")
def lepas(candidate_id: int, db: Session = Depends(get_db),
          user: User = Depends(require_perm("tilik:manage"))):
    rec = _record(db, candidate_id)
    try:
        tilik.release_submission(db, rec, user.id)
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    return tilik.serialize_record(db, rec)


@router.post("/records/{candidate_id}/kirim")
def kirim(candidate_id: int, payload: dict, request: Request,
          db: Session = Depends(get_db),
          user: User = Depends(require_perm("tilik:manage"))):
    rec = _record(db, candidate_id)
    try:
        hasil = tilik.record_submission(
            db, rec, user.id,
            key=str(payload.get("idempotency_key", "")),
            result=str(payload.get("hasil", "")),
            catatan=str(payload.get("catatan", ""))[:1000],
            profile=request.app.state.settings.profile)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    return hasil


@router.post("/cadangan/ambil")
def ambil_cadangan(request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_perm("tilik:manage"))):
    try:
        hasil = tilik.take_backup(db, user.id,
                                  data_dir=request.app.state.settings.data_dir,
                                  profile=request.app.state.settings.profile)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    db.commit()
    return hasil


@router.get("/official/availability")
def official_availability(request: Request, db: Session = Depends(get_db),
                          user: User = Depends(require_perm("tilik:read"))):
    return tilik_official.availability(db, request.app.state.settings)


@router.post("/official/import")
def official_import(payload: dict, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("tilik:official"))):
    try:
        rows = tilik_official.parse_import(payload)
        hasil = tilik_official.import_rows(
            db, request.app.state.settings, rows, user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    db.commit()
    return hasil


@router.post("/records/{candidate_id}/official/check")
def official_check(candidate_id: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_perm("tilik:official"))):
    rec = _record(db, candidate_id)
    try:
        hasil = tilik_official.check_api(db, request.app.state.settings, rec,
                                         user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    db.commit()
    return hasil