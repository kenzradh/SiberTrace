"""Sidik: state machine review manusia + klaim antrean (pencegahan kerja ganda).

Tidak ada kandidat yang bisa menjadi `disetujui_dilaporkan` kecuali melalui
transisi yang dicatat (baris Review) oleh pengguna ber-role review.
Aturan klaim: setiap transisi dari status antrean mensyaratkan klaim hidup
milik pengguna yang mentransisikan.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from .models import ALLOWED_TRANSITIONS, Candidate, Review, utcnow
from .rekam import audit as audit_fn

CLAIM_TTL = timedelta(minutes=15)
_NEEDS_CLAIM = {"menunggu_pemeriksaan", "sedang_dianalisis",
                "butuh_bukti_tambahan", "menunggu_validasi_manusia"}


def claim_candidate(db: Session, cand: Candidate, user_id: int) -> None:
    """Klaim kandidat. Klaim kadaluarsa dapat diambil alih."""
    now = utcnow()
    if cand.claimed_by == user_id:
        cand.claimed_until = now + CLAIM_TTL
        return
    if cand.claimed_by is not None and cand.claimed_until and cand.claimed_until > now:
        raise PermissionError("kandidat sedang diklaim reviewer lain; klaim belum kadaluarsa")
    cand.claimed_by = user_id
    cand.claimed_until = now + CLAIM_TTL
    audit_fn(db, "sidik", "klaim", subjek=f"cand#{cand.id}", user_id=user_id)


def release_candidate(db: Session, cand: Candidate, user_id: int) -> None:
    if cand.claimed_by != user_id:
        raise PermissionError("bukan pemilik klaim")
    cand.claimed_by = None
    cand.claimed_until = None
    audit_fn(db, "sidik", "lepas_klaim", subjek=f"cand#{cand.id}", user_id=user_id)


def transition(db: Session, cand: Candidate, ke: str, alasan: str = "",
               catatan: str = "", user_id: int | None = None,
               mesin: bool = False) -> tuple[bool, str | None]:
    """Transisi status dengan validasi state machine + riwayat (Review)."""
    dari = cand.status
    if ke not in ALLOWED_TRANSITIONS.get(dari, set()):
        return False, f"transisi {dari} -> {ke} tidak diizinkan"
    if not mesin and not (cand.claimed_by == user_id
                          and cand.claimed_until
                          and cand.claimed_until > utcnow()):
        if dari in _NEEDS_CLAIM:
            return False, "klaim antrean tidak hidup; klaim kandidat dulu"
    cand.status = ke
    db.add(Review(candidate_id=cand.id, user_id=user_id, dari_status=dari,
                  ke_status=ke, alasan=alasan[:1000], catatan=catatan[:1000]))
    audit_fn(db, "sidik", "transisi", subjek=f"cand#{cand.id}",
             detail={"dari": dari, "ke": ke, "alasan": alasan[:300], "mesin": mesin},
             user_id=user_id)
    return True, None
