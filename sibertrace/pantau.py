"""Pantau: daftar pantauan, kasus, jadwal, notifikasi, dan audit.

Mode simulasi adalah default. Pemeriksaan nyata tidak melakukan fetch sendiri;
ia hanya menjadwalkan pipeline kandidat yang sama dan tetap tunduk pada izin
sumber/jaringan serta kill switch.
"""
from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from . import mode_lock
from .models import (Candidate, Evidence, PantauCase, PantauCheck,
                     PantauNotification, PantauWatch, ScanResult,
                     TilikOfficialCheck, TilikRecord, utcnow)
from .rekam import audit as audit_fn
from .rintis import filter_domain

WATCH_STATUSES = {"aktif", "dijeda", "diarsipkan"}
CASE_STATUSES = {"terbuka", "dijeda", "diarsipkan"}

class PantauError(RuntimeError):
    pass

def _json(raw: str | None, default):
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default

def official_block_status(db: Session, candidate_id: int | None) -> str:
    if candidate_id is None:
        return "belum_diketahui"
    row = db.scalar(select(TilikOfficialCheck).outerjoin(
        TilikRecord, TilikRecord.id == TilikOfficialCheck.tilik_id).where(
        func.coalesce(TilikOfficialCheck.candidate_id,
                      TilikRecord.candidate_id) == candidate_id,
        TilikOfficialCheck.status_pemblokiran_resmi.in_(
            ("diblokir", "tidak_diblokir")))
        .order_by(TilikOfficialCheck.id.desc()))
    if row is None:
        return "belum_diketahui"
    if row.status_pemblokiran_resmi == "diblokir":
        return "diblokir"
    if row.status_pemblokiran_resmi == "tidak_diblokir":
        return "tidak_diblokir"
    return row.status_pemblokiran_resmi

def _latest_risk(db: Session, cid: int) -> float:
    from .models import RiskScore
    row = db.scalar(select(RiskScore).where(RiskScore.candidate_id == cid)
                    .order_by(RiskScore.id.desc()))
    return row.total if row else 0

def _notification(db: Session, watch: PantauWatch, level: str, judul: str,
                  pesan: str) -> None:
    db.add(PantauNotification(case_id=watch.case_id, watch_id=watch.id,
                              level=level, judul=judul[:256], pesan=pesan[:2000]))

def create_case(db: Session, payload: dict, user_id: int | None = None) -> PantauCase:
    judul = str(payload.get("judul", "")).strip()[:256]
    if not judul:
        raise PantauError("judul kasus wajib diisi")
    prioritas = payload.get("prioritas", 2)
    if type(prioritas) is not int or prioritas not in (1, 2, 3):
        raise PantauError("prioritas harus 1, 2, atau 3")
    case = PantauCase(judul=judul, deskripsi=str(payload.get("deskripsi", ""))[:4000],
                      prioritas=prioritas, owner_id=user_id)
    db.add(case)
    db.flush()
    audit_fn(db, "pantau", "kasus_dibuat", subjek=f"case#{case.id}",
             detail={"judul": judul, "prioritas": prioritas}, user_id=user_id)
    db.commit()
    return case

def list_cases(db: Session, status: str | None = None) -> list[dict]:
    query = select(PantauCase)
    if status:
        query = query.where(PantauCase.status == status)
    rows = db.scalars(query.order_by(PantauCase.prioritas, PantauCase.id.desc())).all()
    out = []
    for case in rows:
        watches = db.scalar(select(func.count(PantauWatch.id)).where(
            PantauWatch.case_id == case.id)) or 0
        active = db.scalar(select(func.count(PantauWatch.id)).where(
            PantauWatch.case_id == case.id,
            PantauWatch.status == "aktif")) or 0
        out.append({"id": case.id, "judul": case.judul, "status": case.status,
                    "prioritas": case.prioritas, "deskripsi": case.deskripsi,
                    "pantauan": watches, "pantauan_aktif": active,
                    "created_at": case.created_at.isoformat() if case.created_at else None,
                    "archived_at": case.archived_at.isoformat() if case.archived_at else None})
    return out

def set_case_status(db: Session, case_id: int, status: str,
                    user_id: int | None = None) -> dict:
    if status not in CASE_STATUSES:
        raise PantauError("status kasus tidak dikenal")
    case = db.get(PantauCase, case_id)
    if case is None:
        raise PantauError("kasus tidak ditemukan")
    if case.status == "diarsipkan" and status != "diarsipkan":
        raise PantauError("kasus arsip tidak dapat dibuka kembali")
    case.status = status
    if status == "diarsipkan":
        case.archived_at = utcnow()
        for watch in db.scalars(select(PantauWatch).where(
                PantauWatch.case_id == case.id, PantauWatch.status == "aktif")).all():
            watch.status = "diarsipkan"
    elif status == "dijeda":
        for watch in db.scalars(select(PantauWatch).where(
                PantauWatch.case_id == case.id, PantauWatch.status == "aktif")).all():
            watch.status = "dijeda"
    audit_fn(db, "pantau", "kasus_status", subjek=f"case#{case.id}",
             detail={"status": status}, user_id=user_id)
    db.commit()
    return {"id": case.id, "status": case.status}

def create_watch(db: Session, payload: dict, settings, user_id: int | None = None) -> PantauWatch:
    candidate_id = payload.get("candidate_id")
    host = str(payload.get("host", "")).strip().lower()[:255]
    case_id = payload.get("case_id")
    if candidate_id is not None and type(candidate_id) is not int:
        raise PantauError("candidate_id harus bilangan bulat")
    cand = db.get(Candidate, candidate_id) if candidate_id else None
    if cand is None and not host:
        raise PantauError("candidate_id atau host wajib diisi")
    if cand is not None:
        host = cand.host
    else:
        ok, reason = filter_domain(host)
        if not ok:
            raise PantauError(reason)
        # Host-only boleh dibuat sebelum kandidat ada; bila sudah ada, ikat
        # sekarang agar pemeriksaan status resmi langsung berjalan.
        cand = db.scalar(select(Candidate).where(
            Candidate.host == host).order_by(Candidate.id))
    if case_id is not None:
        if type(case_id) is not int or db.get(PantauCase, case_id) is None:
            raise PantauError("kasus tidak ditemukan")
    interval = payload.get("interval_hours", 24)
    if type(interval) is not int or not 1 <= interval <= 24 * 30:
        raise PantauError("interval_hours harus 1..720")
    existing = db.scalar(select(PantauWatch).where(
        PantauWatch.case_id == case_id, PantauWatch.host == host))
    if existing is not None:
        raise PantauError("target sudah ada pada daftar pantauan kasus ini")
    watch = PantauWatch(
        case_id=case_id, candidate_id=cand.id if cand else None, host=host,
        target_type="kandidat" if cand else "domain",
        alasan=str(payload.get("alasan", ""))[:2000], interval_hours=interval,
        next_check_at=utcnow(), official_block_status=official_block_status(
            db, cand.id if cand else None),
        created_by=user_id)
    db.add(watch)
    db.flush()
    audit_fn(db, "pantau", "pantauan_dibuat", subjek=f"watch#{watch.id}",
             detail={"host": host, "candidate_id": watch.candidate_id,
                     "interval_hours": interval}, user_id=user_id)
    db.commit()
    return watch

def serialize_watch(db: Session, watch: PantauWatch) -> dict:
    cand = db.get(Candidate, watch.candidate_id) if watch.candidate_id else None
    checks = db.scalars(select(PantauCheck).where(
        PantauCheck.watch_id == watch.id).order_by(PantauCheck.id.desc()).limit(10)).all()
    return {
        "id": watch.id, "case_id": watch.case_id,
        "candidate_id": watch.candidate_id, "host": watch.host,
        "url": cand.url_normatif if cand else "",
        "status_kandidat": cand.status if cand else None,
        "target_type": watch.target_type, "alasan": watch.alasan,
        "status": watch.status, "interval_hours": watch.interval_hours,
        "next_check_at": watch.next_check_at.isoformat() if watch.next_check_at else None,
        "last_check_at": watch.last_check_at.isoformat() if watch.last_check_at else None,
        "official_block_status": official_block_status(db, watch.candidate_id),
        "created_at": watch.created_at.isoformat() if watch.created_at else None,
        "pemeriksaan": [{
            "id": c.id, "checked_at": c.checked_at.isoformat() if c.checked_at else None,
            "mode": c.mode, "status": c.status,
            "official_block_status": c.official_block_status,
            "result": _json(c.result, {}), "error": c.error,
        } for c in checks],
    }

def list_watches(db: Session, status: str | None = None,
                 case_id: int | None = None) -> list[dict]:
    query = select(PantauWatch)
    if status:
        query = query.where(PantauWatch.status == status)
    if case_id is not None:
        query = query.where(PantauWatch.case_id == case_id)
    rows = db.scalars(query.order_by(PantauWatch.next_check_at,
                                     PantauWatch.id.desc())).all()
    return [serialize_watch(db, w) for w in rows]

def set_watch_status(db: Session, watch_id: int, status: str,
                     user_id: int | None = None) -> dict:
    if status not in WATCH_STATUSES:
        raise PantauError("status pantauan tidak dikenal")
    watch = db.get(PantauWatch, watch_id)
    if watch is None:
        raise PantauError("pantauan tidak ditemukan")
    if watch.status == "diarsipkan" and status != "diarsipkan":
        raise PantauError("pantauan arsip tidak dapat diaktifkan")
    watch.status = status
    if status == "aktif":
        watch.next_check_at = utcnow()
    audit_fn(db, "pantau", "pantauan_status", subjek=f"watch#{watch.id}",
             detail={"status": status}, user_id=user_id)
    db.commit()
    return serialize_watch(db, watch)

def _history(db: Session, watch: PantauWatch) -> dict:
    cand = db.get(Candidate, watch.candidate_id) if watch.candidate_id else None
    if cand is None:
        return {"kandidat": None, "domain": {"host": watch.host},
                "scan": [], "bukti": [], "pemeriksaan": []}
    scans = db.scalars(select(ScanResult).where(
        ScanResult.candidate_id == cand.id).order_by(ScanResult.id.desc()).limit(20)).all()
    evidence = db.scalars(select(Evidence).where(
        Evidence.candidate_id == cand.id).order_by(Evidence.id.desc()).limit(50)).all()
    return {
        "kandidat": {"id": cand.id, "url": cand.url_normatif, "status": cand.status,
                     "risiko": _latest_risk(db, cand.id),
                     "created_at": cand.created_at.isoformat() if cand.created_at else None},
        "domain": {"host": cand.host},
        "scan": [{"stage": s.stage, "status": s.status,
                  "selesai": s.selesai.isoformat() if s.selesai else None}
                 for s in scans],
        "bukti": [{"id": e.id, "jenis": e.jenis, "judul": e.judul,
                   "integritas": e.integrity_status,
                   "hash": (e.hash_sha256 or "")[:16],
                   "dikumpulkan_at": e.dikumpulkan_at.isoformat() if e.dikumpulkan_at else None}
                  for e in evidence],
        "pemeriksaan": [{"id": c.id, "checked_at": c.checked_at.isoformat(),
                         "mode": c.mode, "status": c.status,
                         "official_block_status": c.official_block_status}
                        for c in db.scalars(select(PantauCheck).where(
                            PantauCheck.watch_id == watch.id)
                            .order_by(PantauCheck.id.desc()).limit(50)).all()],
    }

def detail(db: Session, watch_id: int) -> dict:
    watch = db.get(PantauWatch, watch_id)
    if watch is None:
        raise PantauError("pantauan tidak ditemukan")
    return {"pantauan": serialize_watch(db, watch), "riwayat": _history(db, watch)}

def _allowed_sources(db: Session, profile: str) -> tuple[bool, str]:
    if profile == "simulasi":
        return True, "simulasi lokal"
    req = mode_lock.requirements(db, "investigasi")
    if not req.get("izin_sumber"):
        return False, "izin sumber belum diberikan"
    if not mode_lock.network_allowed(db, profile):
        return False, "jaringan/kill switch menolak pemeriksaan nyata"
    return True, "izin sumber dan jaringan tersedia"

def _candidate_for_watch(db: Session, watch: PantauWatch) -> Candidate | None:
    if watch.candidate_id is not None:
        return db.get(Candidate, watch.candidate_id)
    cand = db.scalar(select(Candidate).where(
        Candidate.host == watch.host).order_by(Candidate.id))
    if cand is not None:
        watch.candidate_id = cand.id
        watch.target_type = "kandidat"
    return cand

def run_check(db: Session, settings, watch: PantauWatch,
              user_id: int | None = None) -> dict:
    now = utcnow()
    mode = settings.profile
    cand = _candidate_for_watch(db, watch)
    old_status = watch.official_block_status
    result = {"official_block_status": old_status, "mode": mode}
    status = "selesai"
    error = None
    allowed, reason = _allowed_sources(db, mode)
    if not allowed:
        status = "terkunci"
        error = reason
        _notification(db, watch, "warn", "Pemeriksaan terkunci", reason)
    elif mode != "simulasi" and cand is not None:
        from .pipeline import start_pipeline
        # Jangan commit di tengah: PantauCheck harus satu transaksi dengan job.
        start_pipeline(db, [cand.id], commit=False)
        status = "dijadwalkan"
        result["pipeline"] = "dijadwalkan"
    else:
        if cand is None:
            status = "belum_ada"
            _notification(db, watch, "warn", "Target belum ada",
                          f"Host {watch.host} belum ada di bank kandidat")
        else:
            evidence = db.scalar(select(func.count(Evidence.id)).where(
                Evidence.candidate_id == cand.id)) or 0
            invalid = db.scalar(select(func.count(Evidence.id)).where(
                Evidence.candidate_id == cand.id,
                Evidence.integrity_status.in_(("invalid", "hilang")))) or 0
            scans = db.scalar(select(func.count(ScanResult.id)).where(
                ScanResult.candidate_id == cand.id)) or 0
            result.update({"kandidat_id": cand.id, "status_kandidat": cand.status,
                           "bukti": evidence, "bukti_invalid": invalid,
                           "scan": scans, "risiko": _latest_risk(db, cand.id)})
            if invalid:
                _notification(db, watch, "high", "Bukti tidak valid",
                              f"{invalid} bukti kandidat {cand.url_normatif} tidak valid")
    new_status = official_block_status(db, watch.candidate_id)
    if new_status != old_status:
        level = "high" if new_status == "diblokir" else "info"
        _notification(db, watch, level, "Status blokir resmi berubah",
                      f"{watch.host}: {old_status} -> {new_status}")
        result["perubahan_status"] = True
    watch.last_check_at = now
    watch.next_check_at = now + timedelta(hours=watch.interval_hours)
    watch.official_block_status = new_status
    db.add(PantauCheck(watch_id=watch.id, checked_at=now, mode=mode, status=status,
                       official_block_status=new_status,
                       result=json.dumps(result, ensure_ascii=False)[:8000],
                       next_check_at=watch.next_check_at, error=error))
    audit_fn(db, "pantau", "pemeriksaan", subjek=f"watch#{watch.id}",
             detail={"status": status, "mode": mode, "hasil": result},
             user_id=user_id)
    db.commit()
    return {"watch_id": watch.id, "status": status, "mode": mode,
            "result": result, "next_check_at": watch.next_check_at.isoformat()}

def _claim_watch(db: Session, watch: PantauWatch, now) -> bool:
    """Klaim atomik: pemanggil dengan snapshot basi tidak boleh memeriksa ulang."""
    claim = db.execute(
        update(PantauWatch).where(
            PantauWatch.id == watch.id, PantauWatch.status == "aktif",
            (PantauWatch.next_check_at.is_(None))
            | (PantauWatch.next_check_at <= now))
        .values(next_check_at=now + timedelta(hours=watch.interval_hours))
        .execution_options(synchronize_session=False))
    db.commit()
    return claim.rowcount == 1

def _fail_watch(db: Session, watch_id: int, error: Exception,
                user_id: int | None, claimed_at) -> None:
    """Kembalikan jadwal yang gagal agar pemeriksaan berikutnya mencoba lagi."""
    watch = db.get(PantauWatch, watch_id)
    if watch is not None and watch.status == "aktif":
        checked = db.scalar(select(PantauCheck.id).where(
            PantauCheck.watch_id == watch_id,
            PantauCheck.checked_at >= claimed_at))
        if checked is None:
            watch.next_check_at = claimed_at
    audit_fn(db, "pantau", "pemeriksaan_gagal", subjek=f"watch#{watch_id}",
             detail={"error": f"{type(error).__name__}: {error}"[:500]},
             user_id=user_id)
    db.commit()

def run_due(db: Session, settings, user_id: int | None = None,
            limit: int = 50) -> dict:
    if type(limit) is not int or limit <= 0:
        return {"diperiksa": 0, "gagal": 0, "terkunci": 0,
                "notifikasi": 0, "hasil": []}
    now = utcnow()
    rows = db.scalars(select(PantauWatch).where(
        PantauWatch.status == "aktif",
        (PantauWatch.next_check_at.is_(None)) | (PantauWatch.next_check_at <= now))
        .order_by(PantauWatch.next_check_at, PantauWatch.id).limit(min(500, limit))
    ).all()
    before = db.scalar(select(func.count(PantauNotification.id))) or 0
    hasil = []
    gagal = 0
    for watch in rows:
        watch_id = watch.id
        if not _claim_watch(db, watch, now):
            continue
        try:
            hasil.append(run_check(db, settings, watch, user_id=user_id))
        except Exception as exc:  # noqa: BLE001 - satu watch gagal tidak menghentikan sisanya
            db.rollback()
            try:
                _fail_watch(db, watch_id, exc, user_id, now)
            except Exception:  # noqa: BLE001 - kompensasi gagal tidak boleh menghentikan batch
                db.rollback()
            gagal += 1
    after = db.scalar(select(func.count(PantauNotification.id))) or 0
    return {"diperiksa": len(hasil), "gagal": gagal,
            "terkunci": sum(1 for item in hasil if item["status"] == "terkunci"),
            "notifikasi": max(0, after - before), "hasil": hasil}

def notifications(db: Session, status: str | None = None, page: int = 1,
                  per_page: int = 50) -> dict:
    query = select(PantauNotification)
    if status:
        query = query.where(PantauNotification.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = max(1, page)
    per_page = max(1, min(200, per_page))
    rows = db.scalars(query.order_by(PantauNotification.id.desc())
                      .offset((page - 1) * per_page).limit(per_page)).all()
    return {"total": total, "page": page, "items": [{
        "id": n.id, "case_id": n.case_id, "watch_id": n.watch_id,
        "level": n.level, "judul": n.judul, "pesan": n.pesan,
        "status": n.status,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    } for n in rows]}

def mark_notification(db: Session, notification_id: int,
                      user_id: int | None = None) -> dict:
    row = db.get(PantauNotification, notification_id)
    if row is None:
        raise PantauError("notifikasi tidak ditemukan")
    row.status = "dibaca"
    audit_fn(db, "pantau", "notifikasi_dibaca", subjek=f"notif#{row.id}",
             user_id=user_id)
    db.commit()
    return {"id": row.id, "status": row.status}

def summary(db: Session) -> dict:
    total_case = db.scalar(select(func.count(PantauCase.id))) or 0
    total_watch = db.scalar(select(func.count(PantauWatch.id))) or 0
    active = db.scalar(select(func.count(PantauWatch.id)).where(
        PantauWatch.status == "aktif")) or 0
    due = db.scalar(select(func.count(PantauWatch.id)).where(
        PantauWatch.status == "aktif",
        (PantauWatch.next_check_at.is_(None)) | (
            PantauWatch.next_check_at <= utcnow()))) or 0
    new_notif = db.scalar(select(func.count(PantauNotification.id)).where(
        PantauNotification.status == "baru")) or 0
    blocked = db.scalar(select(func.count(PantauWatch.id)).where(
        PantauWatch.official_block_status == "diblokir")) or 0
    return {"kasus": total_case, "pantauan": total_watch, "aktif": active,
            "jatuh_tempo": due, "notifikasi_baru": new_notif,
            "target_diblokir": blocked,
            "catatan": "Mode simulasi default; jadwal nyata butuh izin sumber."}
