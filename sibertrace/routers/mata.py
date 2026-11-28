"""Router Mata: analisis visual snapshot lokal (tanpa OCR otomatis)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import mata
from ..deps import get_db
from ..models import Candidate, User
from ..security import require_perm

router = APIRouter(prefix="/api/mata")

@router.get("/candidates/{candidate_id}")
def analisis(candidate_id: int, db: Session = Depends(get_db),
             user: User = Depends(require_perm("mata:read"))):
    cand = db.get(Candidate, candidate_id)
    if cand is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    return mata.analyze_candidate(db, cand, user_id=None, store=False)

@router.post("/candidates/{candidate_id}/analisis")
def simpan(candidate_id: int, db: Session = Depends(get_db),
           user: User = Depends(require_perm("mata:write"))):
    cand = db.get(Candidate, candidate_id)
    if cand is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    hasil = mata.analyze_candidate(db, cand, user_id=user.id, store=True)
    if hasil.get("status") != "selesai":
        db.rollback()
        raise HTTPException(404, hasil.get("alasan", "snapshot tidak tersedia"))
    db.commit()
    return hasil
