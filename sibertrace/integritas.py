"""ST-004: integritas bukti.

Persetujuan/ekspor tidak boleh hanya karena ada baris bukti. Hash aktual
dihitung ulang, riwayat pemeriksaan disimpan, dan kelayakan laporan dicabut
bila bukti berubah sampai diperiksa ulang.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (Candidate, Evidence, EvidenceCheck, Investigation,
                     Review, utcnow)
from .rekam import audit as audit_fn


def compute_hash(ev: Evidence, data_dir: str | None = None) -> tuple[str | None, str]:
    """Kembalikan (hash_aktual atau None, catatan)."""
    if ev.konten_path:
        p = Path(ev.konten_path)
        if not p.is_absolute():
            p = Path(data_dir or ".") / p
        try:
            return hashlib.sha256(p.read_bytes()).hexdigest(), ""
        except OSError:
            return None, "berkas bukti tidak ditemukan"
    if ev.konten_text is not None:
        return hashlib.sha256(ev.konten_text.encode()).hexdigest(), ""
    return None, "tidak ada konten bukti"


def verify_evidence(db: Session, ev: Evidence, user_id: int | None = None,
                    data_dir: str | None = None) -> dict:
    actual, note = compute_hash(ev, data_dir)
    if actual is None:
        status = "hilang"
        catatan = note
    elif actual == ev.hash_sha256:
        status = "valid"
        catatan = "hash cocok"
    else:
        status = "invalid"
        catatan = "hash tidak cocok (bukti berubah)"
    ev.integrity_status = status
    ev.integrity_checked_at = utcnow()
    db.add(EvidenceCheck(evidence_id=ev.id, candidate_id=ev.candidate_id,
                         status=status, hash_expected=ev.hash_sha256,
                         hash_actual=actual or "", checked_by=user_id,
                         catatan=catatan))
    return {"evidence_id": ev.id, "status": status, "hash_expected": ev.hash_sha256,
            "hash_actual": actual, "catatan": catatan}


def verify_candidate(db: Session, cand: Candidate, user_id: int | None = None,
                     data_dir: str | None = None) -> dict:
    """Periksa semua bukti kandidat + kelayakan persetujuan/ekspor."""
    evs = list(db.scalars(select(Evidence).where(
        Evidence.candidate_id == cand.id)).all())
    checks = [verify_evidence(db, e, user_id=user_id, data_dir=data_dir) for e in evs]
    inv = db.scalar(select(Investigation).where(Investigation.candidate_id == cand.id))
    reasons: list[str] = []
    if not evs:
        reasons.append("tidak ada bukti")
    if any(c["status"] != "valid" for c in checks):
        reasons.append("ada bukti tidak valid/hilang")
    if any(not e.lengkap for e in evs):
        reasons.append("ada bukti tidak lengkap")
    if inv is None:
        reasons.append("investigasi belum ada")
    elif any(e.pipeline_version != inv.pipeline_version for e in evs):
        reasons.append("bukti bukan dari versi investigasi yang benar")
    if not any(e.jenis in ("teks", "snapshot_html") for e in evs):
        reasons.append("tidak ada bukti teks/snapshot")
    if any(e.sumber and e.sumber != cand.url_normatif for e in evs):
        reasons.append("ada bukti tidak terhubung ke URL kandidat")
    return {"layak": not reasons, "alasan": reasons, "checks": checks,
            "jumlah_bukti": len(evs)}


def revoke_if_invalid(db: Session, cand: Candidate, user_id: int | None = None,
                      data_dir: str | None = None) -> bool:
    """Cabut kelayakan laporan bila bukti berubah (status dikembalikan)."""
    report = verify_candidate(db, cand, user_id=user_id, data_dir=data_dir)
    if report["layak"]:
        return False
    if cand.status in ("disetujui_dilaporkan",):
        dari = cand.status
        cand.status = "menunggu_validasi_manusia"
        db.add(Review(candidate_id=cand.id, user_id=user_id, dari_status=dari,
                      ke_status=cand.status,
                      alasan="integritas bukti gagal; persetujuan dicabut",
                      catatan="; ".join(report["alasan"])[:1000]))
        audit_fn(db, "bukti", "persetujuan_dicabut", subjek=f"cand#{cand.id}",
                 detail={"alasan": report["alasan"]}, user_id=user_id)
    return True
