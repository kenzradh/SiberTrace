"""Sidik: state machine review manusia + klaim antrean atomik.

Klaim memakai UPDATE bersyarat sehingga dua reviewer tidak bisa mengklaim
kandidat yang sama secara bersamaan.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from .models import ALLOWED_TRANSITIONS, Candidate, Review, utcnow
from .rekam import audit as audit_fn

CLAIM_TTL = timedelta(minutes=15)
_NEEDS_CLAIM = {"menunggu_pemeriksaan", "sedang_dianalisis",
                "butuh_bukti_tambahan", "menunggu_validasi_manusia"}


def claim_candidate(db: Session, cand: Candidate, user_id: int) -> None:
    now = utcnow()
    res = db.execute(update(Candidate).where(
        Candidate.id == cand.id,
        or_(Candidate.claimed_by.is_(None), Candidate.claimed_by == user_id,
            Candidate.claimed_until.is_(None), Candidate.claimed_until < now),
    ).values(claimed_by=user_id, claimed_until=now + CLAIM_TTL))
    db.commit()
    if res.rowcount != 1:
        raise PermissionError("kandidat sedang diklaim reviewer lain; klaim belum kadaluarsa")
    db.refresh(cand)
    audit_fn(db, "sidik", "klaim", subjek=f"cand#{cand.id}", user_id=user_id)
    db.commit()


def release_candidate(db: Session, cand: Candidate, user_id: int) -> None:
    res = db.execute(update(Candidate).where(
        Candidate.id == cand.id, Candidate.claimed_by == user_id,
    ).values(claimed_by=None, claimed_until=None))
    db.commit()
    if res.rowcount != 1:
        raise PermissionError("bukan pemilik klaim")
    db.refresh(cand)
    audit_fn(db, "sidik", "lepas_klaim", subjek=f"cand#{cand.id}", user_id=user_id)
    db.commit()


def transition(db: Session, cand: Candidate, ke: str, alasan: str = "",
               catatan: str = "", user_id: int | None = None,
               mesin: bool = False) -> tuple[bool, str | None]:
    with db.no_autoflush:
        dari = cand.status
        if ke not in ALLOWED_TRANSITIONS.get(dari, set()):
            return False, f"transisi {dari} -> {ke} tidak diizinkan"
        stmt = update(Candidate).where(Candidate.id == cand.id, Candidate.status == dari)
        if not mesin and dari in _NEEDS_CLAIM:
            if user_id is None:
                return False, "klaim antrean tidak hidup; klaim kandidat dulu"
            stmt = stmt.where(Candidate.claimed_by == user_id,
                              Candidate.claimed_until > utcnow())
        res = db.execute(stmt.values(status=ke).execution_options(synchronize_session=False))
        # Drop stale pending edits before a later caller commit can overwrite the winner.
        if res.rowcount != 1:
            db.expire(cand)
            return False, "status atau klaim antrean berubah; muat ulang dan klaim kandidat dulu"
        db.refresh(cand)
    db.add(Review(candidate_id=cand.id, user_id=user_id, dari_status=dari,
                  ke_status=ke, alasan=alasan[:1000], catatan=catatan[:1000]))
    audit_fn(db, "sidik", "transisi", subjek=f"cand#{cand.id}",
             detail={"dari": dari, "ke": ke, "alasan": alasan[:300], "mesin": mesin},
             user_id=user_id)
    return True, None
