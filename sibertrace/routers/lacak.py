"""Router Lacak + Jaring: korelasi domain dan visualisasi berbukti."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import lacak
from ..deps import get_db
from ..models import LacakRelation, User
from ..security import require_perm

router = APIRouter(prefix="/api/lacak")

@router.get("/ringkasan")
def ringkasan(db: Session = Depends(get_db),
              user: User = Depends(require_perm("lacak:read"))):
    relations = db.query(LacakRelation).all()
    per_verdict: dict[str, int] = {}
    for rel in relations:
        per_verdict[rel.verdict] = per_verdict.get(rel.verdict, 0) + 1
    return {"relasi": len(relations), "per_verdict": per_verdict,
            "catatan": "Skor hubungan bukan putusan hukum."}

@router.get("/relations")
def relations(verdict: str | None = None, page: int = 1, per_page: int = 50,
              db: Session = Depends(get_db),
              user: User = Depends(require_perm("lacak:read"))):
    return lacak.list_relations(db, verdict=verdict, page=page, per_page=per_page)

@router.post("/analisis")
def analisis(payload: dict, db: Session = Depends(get_db),
             user: User = Depends(require_perm("lacak:write"))):
    ids = payload.get("candidate_ids")
    if ids is not None and (not isinstance(ids, list)
                            or len(ids) > 10000
                            or not all(type(i) is int for i in ids)):
        raise HTTPException(400, "candidate_ids harus daftar bilangan bulat")
    min_rel = payload.get("min_relationship", 0.20)
    if type(min_rel) not in (int, float) or not 0 <= float(min_rel) <= 1:
        raise HTTPException(400, "min_relationship harus 0..1")
    hasil = lacak.analyze(db, candidate_ids=ids,
                          min_relationship=float(min_rel), user_id=user.id)
    db.commit()
    return hasil

@router.post("/relations/{relation_id}/review")
def review(relation_id: int, payload: dict, db: Session = Depends(get_db),
           user: User = Depends(require_perm("lacak:write"))):
    status = str(payload.get("status", ""))
    if status not in {"belum_direview", "dikonfirmasi", "ditolak"}:
        raise HTTPException(400, "status review tidak dikenal")
    rel = db.get(LacakRelation, relation_id)
    if rel is None:
        raise HTTPException(404, "relasi tidak ditemukan")
    rel.review_status = status
    from ..rekam import audit
    audit(db, "lacak", "review_relasi", subjek=f"rel#{rel.id}",
          detail={"status": status}, user_id=user.id)
    db.commit()
    return lacak.serialize_relation(db, rel)

@router.get("/graph")
def graph(min_evidence: float = 0.1, min_relationship: float = 0.2,
          db: Session = Depends(get_db),
          user: User = Depends(require_perm("lacak:read"))):
    return lacak.graph(db, min_evidence=min_evidence,
                       min_relationship=min_relationship)
