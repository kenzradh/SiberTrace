"""Satu pusat operasi: Rintis → Impor → Saring → Sisir/Nalar/Mata/Jejak →
Bukti → Lacak/Jaring → Pantau → Sidik/Tilik → Lapor.

Tidak ada bank kandidat kedua dan tidak ada mesin investigasi kedua. Semua
tahap memakai Candidate, Investigation/Job, Evidence, Tilik yang sama.
"""
from __future__ import annotations

import json
import secrets
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from . import lacak, mata, pantau, rintis
from .models import (Candidate, Evidence, Investigation, Job, LacakRelation,
                     OperationEvent, OperationMember, OperationRun, Report,
                     ReportItem, RiskScore, ScanResult, TilikRecord, utcnow)
from .pipeline import process_jobs_once, start_pipeline
from .rekam import audit as audit_fn
from .sources import import_urls

DEFAULT_LIMITS = {
    "max_kandidat_per_siklus": 50,
    "max_rintis_per_siklus": 100,
    "max_analisis_lacak": 200,
    "max_pemeriksaan_pantau": 50,
    "max_jobs_per_siklus": 200,
    "max_mata_per_siklus": 50,
}
DEFAULT_ENGINES = {
    "rintis": True, "impor": True, "pipeline": True, "mata": True,
    "lacak": True, "pantau": True,
}

class OperationError(RuntimeError):
    pass

def _json(raw: str | None, default):
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default

def _event(db: Session, op: OperationRun, stage: str, status: str,
           detail: dict | None = None) -> None:
    db.add(OperationEvent(operation_id=op.id, stage=stage, status=status,
                          detail=json.dumps(detail or {}, ensure_ascii=False)[:8000]))
    op.current_stage = stage
    db.flush()

def create(db: Session, payload: dict, settings, user_id: int | None = None) -> OperationRun:
    nama = str(payload.get("nama", "")).strip()[:128] or "Operasi"
    config = payload.get("config") or {}
    if not isinstance(config, dict):
        raise OperationError("config harus objek")
    engines = dict(DEFAULT_ENGINES)
    raw_engines = config.get("mesin", {})
    if raw_engines is not None and not isinstance(raw_engines, dict):
        raise OperationError("config.mesin harus objek")
    for key, value in (raw_engines or {}).items():
        if key in engines and isinstance(value, bool):
            engines[key] = value
    adapter = str(config.get("rintis_adapter", "fixture_domain"))[:32]
    if adapter not in rintis.ADAPTER_INFO:
        raise OperationError("adapter Rintis tidak dikenal")
    urls = config.get("impor_urls", [])
    if not isinstance(urls, list) or len(urls) > 1000 or not all(
            isinstance(u, str) for u in urls):
        raise OperationError("config.impor_urls harus daftar URL maksimal 1000")
    limits = dict(DEFAULT_LIMITS)
    raw_limits = payload.get("limits", {})
    if raw_limits is not None and not isinstance(raw_limits, dict):
        raise OperationError("limits harus objek")
    for key, value in (raw_limits or {}).items():
        if key in limits:
            if type(value) is not int or not 0 <= value <= 100000:
                raise OperationError(f"{key} harus bilangan bulat 0..100000")
            limits[key] = value
    op = OperationRun(
        nama=nama, profile=settings.profile, mode=settings.profile, status="draf",
        config=json.dumps({**config, "mesin": engines, "rintis_adapter": adapter,
                           "impor_urls": urls}, ensure_ascii=False),
        limits=json.dumps(limits), user_id=user_id)
    db.add(op)
    db.flush()
    audit_fn(db, "operasi", "dibuat", subjek=f"op#{op.id}",
             detail={"nama": nama, "mesin": engines}, user_id=user_id)
    db.commit()
    return op

def serialize(op: OperationRun, detail: bool = False) -> dict:
    return {
        "id": op.id, "nama": op.nama, "profile": op.profile, "mode": op.mode,
        "status": op.status, "current_stage": op.current_stage,
        "config": _json(op.config, {}), "limits": _json(op.limits, {}),
        "checkpoint": _json(op.checkpoint, {}), "stats": _json(op.stats, {}),
        "error": op.error,
        "started_at": op.started_at.isoformat() if op.started_at else None,
        "updated_at": op.updated_at.isoformat() if op.updated_at else None,
        "finished_at": op.finished_at.isoformat() if op.finished_at else None,
    }

def list_runs(db: Session) -> list[dict]:
    return [serialize(o) for o in db.scalars(select(OperationRun)
                                             .order_by(OperationRun.id.desc())).all()]

def detail(db: Session, operation_id: int) -> dict:
    op = db.get(OperationRun, operation_id)
    if op is None:
        raise OperationError("operasi tidak ditemukan")
    data = serialize(op)
    data["events"] = [{"stage": e.stage, "status": e.status,
                       "detail": _json(e.detail, {}),
                       "created_at": e.created_at.isoformat() if e.created_at else None}
                      for e in db.scalars(select(OperationEvent).where(
                          OperationEvent.operation_id == op.id)
                          .order_by(OperationEvent.id.desc()).limit(100)).all()]
    return data

def _member_ids(db: Session, operation_id: int):
    return select(OperationMember.candidate_id).where(
        OperationMember.operation_id == operation_id)


def _version(cand: Candidate) -> str:
    return cand.updated_at.isoformat() if cand.updated_at else ""


def _register_specific_members(db: Session, operation_id: int,
                               candidate_ids: list[int]) -> None:
    for cid in dict.fromkeys(candidate_ids):
        if db.get(Candidate, cid) is not None and db.scalar(select(OperationMember.id).where(
                OperationMember.operation_id == operation_id,
                OperationMember.candidate_id == cid)) is None:
            db.add(OperationMember(operation_id=operation_id, candidate_id=cid))
    db.flush()

def _register_window(db: Session, operation_id: int, after_id: int,
                     limit: int) -> list[int]:
    """Return unassociated, bounded shared-bank page; membership stays scoped."""
    if limit <= 0:
        return []
    rows = db.scalars(select(Candidate.id).where(
        Candidate.id > after_id, Candidate.status != "sudah_dilaporkan",
        ~Candidate.id.in_(select(OperationMember.candidate_id).where(
            OperationMember.operation_id == operation_id)))
        .order_by(Candidate.id).limit(limit)).all()
    _register_specific_members(db, operation_id, rows)
    return list(rows)


def _member_windows(db: Session, operation_id: int, column: str) -> list[tuple]:
    """Rows whose recorded version lags the candidate (changed after processing)."""
    version_column = getattr(OperationMember, column)
    pending_column = getattr(OperationMember, f"{column.split('_')[0]}_pending_version")
    rows = db.execute(select(OperationMember.id, OperationMember.candidate_id,
                             version_column, Candidate.updated_at)
        .join(Candidate, Candidate.id == OperationMember.candidate_id)
        .where(OperationMember.operation_id == operation_id,
               Candidate.status != "sudah_dilaporkan")
        .order_by(OperationMember.id)).all()
    windows = []
    for mid, cid, version, updated_at in rows:
        current = updated_at.isoformat() if updated_at else ""
        attempted = db.scalar(select(pending_column).where(
            OperationMember.id == mid)) or ""
        if version != current and attempted != current:
            windows.append((mid, cid, version, current))
    return windows


def _pending_windows(db: Session, operation_id: int, column: str,
                     pending_column: str) -> list[tuple]:
    """Candidates changed since last enqueue; persist pending marker before work."""
    version_column = getattr(OperationMember, column)
    pending = getattr(OperationMember, pending_column)
    rows = db.execute(select(OperationMember.id, OperationMember.candidate_id,
                             version_column, pending, Candidate.updated_at)
        .join(Candidate, Candidate.id == OperationMember.candidate_id)
        .where(OperationMember.operation_id == operation_id,
               Candidate.status != "sudah_dilaporkan")
        .order_by(OperationMember.id)).all()
    result = []
    for mid, cid, done, attempted, updated_at in rows:
        current = updated_at.isoformat() if updated_at else ""
        if done != current and attempted != current:
            result.append((mid, cid, current))
    return result


def _stats(db: Session, operation_id: int) -> dict:
    member = _member_ids(db, operation_id)
    investigation = select(Investigation.candidate_id).where(
        Investigation.candidate_id.in_(member))
    return {
        "kandidat": db.scalar(select(func.count(OperationMember.id)).where(
            OperationMember.operation_id == operation_id)) or 0,
        "investigasi": db.scalar(select(func.count(Investigation.id)).where(
            Investigation.candidate_id.in_(member))) or 0,
        "job_antrian": db.scalar(select(func.count(Job.id)).where(
            Job.investigation_id.in_(investigation), Job.status == "antrian")) or 0,
        "job_berjalan": db.scalar(select(func.count(Job.id)).where(
            Job.investigation_id.in_(investigation), Job.status == "berjalan")) or 0,
        "job_selesai": db.scalar(select(func.count(Job.id)).where(
            Job.investigation_id.in_(investigation), Job.status == "selesai")) or 0,
        "job_gagal": db.scalar(select(func.count(Job.id)).where(
            Job.investigation_id.in_(investigation), Job.status == "gagal")) or 0,
        "bukti": db.scalar(select(func.count(Evidence.id)).where(
            Evidence.candidate_id.in_(member))) or 0,
        "risiko": db.scalar(select(func.count(RiskScore.id)).where(
            RiskScore.candidate_id.in_(member))) or 0,
        "relasi_lacak": db.scalar(select(func.count(LacakRelation.id)).where(
            LacakRelation.candidate_id.in_(member))) or 0,
        "tilik": db.scalar(select(func.count(TilikRecord.id)).where(
            TilikRecord.candidate_id.in_(member))) or 0,
        "laporan": db.scalar(select(func.count(ReportItem.id)).where(
            ReportItem.candidate_id.in_(member))) or 0,
        "pantau": db.scalar(select(func.count(pantau.PantauWatch.id)).where(
            pantau.PantauWatch.candidate_id.in_(member))) or 0,
    }

def set_status(db: Session, operation_id: int, status: str,
               user_id: int | None = None) -> dict:
    if status not in {"berjalan", "dijeda", "dihentikan", "draf", "selesai"}:
        raise OperationError("status operasi tidak dikenal")
    now = utcnow()
    stmt = update(OperationRun).where(OperationRun.id == operation_id)
    if status != "selesai":
        stmt = stmt.where(OperationRun.status != "selesai")
    if status in ("berjalan", "draf"):
        stmt = stmt.where(OperationRun.claim_token == "")
    values = {"status": status}
    if status == "berjalan":
        values.update(finished_at=None, error=None,
                      started_at=func.coalesce(OperationRun.started_at, now))
    elif status in ("selesai", "dihentikan"):
        values["finished_at"] = now
    if db.execute(stmt.values(**values)).rowcount != 1:
        db.rollback()
        raise OperationError("siklus operasi sedang berjalan atau status tidak dapat diubah")
    op = db.get(OperationRun, operation_id, populate_existing=True)
    _event(db, op, "kendali", status)
    audit_fn(db, "operasi", "kendali", subjek=f"op#{op.id}",
             detail={"status": status}, user_id=user_id)
    db.commit()
    return serialize(op)

def _claim_cycle(db: Session, operation_id: int,
                 stale_seconds: int = 300) -> str | None:
    now = utcnow()
    token = secrets.token_hex(32)
    stale_before = now - timedelta(seconds=max(1, stale_seconds))
    result = db.execute(update(OperationRun).where(
        OperationRun.id == operation_id,
        ~OperationRun.status.in_(("selesai", "dihentikan")),
        ((OperationRun.claim_token == "") |
         (OperationRun.claim_heartbeat_at < stale_before) |
         OperationRun.claim_heartbeat_at.is_(None))
    ).values(claim_token=token, claim_heartbeat_at=now)
       .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        return None
    db.commit()
    return token


def _owned_update(db: Session, operation_id: int, token: str, **values) -> bool:
    return db.execute(update(OperationRun).where(
        OperationRun.id == operation_id, OperationRun.claim_token == token
    ).values(claim_heartbeat_at=utcnow(), **values)
       .execution_options(synchronize_session=False)).rowcount == 1


def _finish_cycle(db: Session, operation_id: int, token: str,
                  checkpoint: dict, stats: dict) -> bool:
    return _owned_update(db, operation_id, token, claim_token="",
                         checkpoint=json.dumps(checkpoint, ensure_ascii=False),
                         stats=json.dumps(stats, ensure_ascii=False))


def run_cycle(db: Session, settings, operation_id: int,
              user_id: int | None = None) -> dict:
    token = _claim_cycle(db, operation_id, getattr(settings, "operation_claim_seconds", 300))
    if token is None:
        raise OperationError("siklus operasi sedang berjalan atau diklaim")
    db.expire_all()
    op = db.get(OperationRun, operation_id)
    if op is None or op.status in ("selesai", "dihentikan"):
        db.rollback()
        raise OperationError("operasi sudah berhenti atau tidak ditemukan")
    op.status = "berjalan"
    op.error = None
    op.finished_at = None
    if op.started_at is None:
        op.started_at = utcnow()
    config = _json(op.config, {})
    limits = {**DEFAULT_LIMITS, **_json(op.limits, {})}
    engines = {**DEFAULT_ENGINES, **(config.get("mesin") or {})}
    checkpoint = _json(op.checkpoint, {})
    stats = _json(op.stats, {})
    cycle = int(checkpoint.get("siklus", 0)) + 1
    checkpoint["siklus"] = cycle
    checkpoint.setdefault("kandidat_terakhir", 0)
    checkpoint.setdefault("lacak_terakhir", 0)
    stats.setdefault("siklus", 0)
    stats["siklus"] = cycle
    stats.setdefault("rintis_diterima", 0)
    stats.setdefault("impor_dibuat", 0)
    stats.setdefault("mata_dianalisis", 0)
    stats.setdefault("lacak_pasangan", 0)
    stats.setdefault("pantau_diperiksa", 0)
    _event(db, op, "mulai", "berjalan", {"siklus": cycle})
    db.commit()

    def fence() -> None:
        if not _owned_update(db, operation_id, token):
            raise OperationError("lease siklus diambil alih")
        db.refresh(op)

    def stage_event(stage, status, detail=None):
        fence()
        _event(db, op, stage, status, detail)

    def stopped() -> bool:
        fence()
        stopped_now = op.status in ("dijeda", "dihentikan", "selesai")
        db.commit()
        return stopped_now

    def finish_pause() -> dict:
        fence()
        stats["aktual"] = _stats(db, operation_id)
        _finish_cycle(db, operation_id, token, checkpoint, stats)
        _event(db, op, "dijeda", op.status, {"siklus": cycle})
        db.commit()
        db.refresh(op)
        return {"operation": serialize(op), "status": op.status}

    try:
        if engines.get("rintis") and limits["max_rintis_per_siklus"] > 0:
            stage_event("rintis", "berjalan")
            db.commit()
            hasil = rintis.start_run(
                db, settings, config.get("rintis_adapter", "fixture_domain"),
                params={"max": limits["max_rintis_per_siklus"],
                        "offset": int(checkpoint.get("rintis_terakhir", 0))},
                user_id=user_id, queue=False)
            _register_specific_members(db, operation_id,
                                       [int(cid) for cid in hasil.get("candidate_ids", [])])
            if hasil.get("status") == "dijeda":
                checkpoint["rintis_terakhir"] = int(hasil.get("cursor", 0))
                op.status = "dijeda"
                stage_event("rintis", "dijeda", hasil)
                db.commit()
                return finish_pause()
            if hasil.get("status") != "selesai":
                status = hasil.get("status", "gagal")
                stage_event("rintis", status, hasil)
                db.commit()
                raise OperationError(
                    f"Rintis gagal: {hasil.get('error') or status}")
            checkpoint["rintis_terakhir"] = int(hasil.get("cursor", 0))
            stats["rintis_diterima"] += int(hasil.get("diterima", 0))
            stage_event("rintis", "selesai", hasil)
            db.commit()
        if stopped():
            return finish_pause()
        if engines.get("impor"):
            urls = config.get("impor_urls") or []
            if urls:
                stage_event("impor", "berjalan", {"urls": len(urls)})
                db.commit()
                hasil = import_urls(
                    db, urls, user_id=user_id,
                    simulasi=(settings.profile == "simulasi"),
                    profile=settings.profile, commit=False)
                imported_ids = [int(item["candidate_id"])
                                for item in hasil.get("hasil", [])
                                if item.get("candidate_id") is not None]
                _register_specific_members(db, operation_id, imported_ids)
                stats["impor_dibuat"] += int(hasil["ringkasan"].get("dibuat", 0))
                stage_event("impor", "selesai", hasil["ringkasan"])
                db.commit()
        if stopped():
            return finish_pause()
        if engines.get("pipeline"):
            stage_event("saring_sisir_nalar_jejak_bukti", "berjalan")
            db.commit()
            after_id = int(checkpoint.get("kandidat_terakhir", 0))
            ids = _register_window(db, operation_id, after_id,
                                   limits["max_kandidat_per_siklus"])
            pending = _pending_windows(db, operation_id, "pipeline_version",
                                       "pipeline_pending_version")
            pending_ids = [cid for _mid, cid, _version in pending]
            process_ids = list(dict.fromkeys(ids + pending_ids))
            for cid in process_ids:
                member = db.scalar(select(OperationMember).where(
                    OperationMember.operation_id == operation_id,
                    OperationMember.candidate_id == cid))
                cand = db.get(Candidate, cid)
                if member is not None and cand is not None:
                    member.pipeline_pending_version = _version(cand)
            db.commit()
            if process_ids:
                start_pipeline(db, process_ids)
            db.commit()
            processed = process_jobs_once(
                db, settings, limit=limits["max_jobs_per_siklus"],
                worker_id=f"operasi-{op.id}")
            db.commit()
            for cid in process_ids:
                member = db.scalar(select(OperationMember).where(
                    OperationMember.operation_id == operation_id,
                    OperationMember.candidate_id == cid))
                cand = db.get(Candidate, cid, populate_existing=True)
                if member is not None and cand is not None:
                    member.pipeline_version = _version(cand)
            if ids:
                checkpoint["kandidat_terakhir"] = max(after_id, max(ids))
            stats["job_diproses_siklus"] = processed
            stage_event("saring_sisir_nalar_jejak_bukti", "selesai",
                   {"kandidat": len(ids), "job": processed})
            db.commit()
        if stopped():
            return finish_pause()
        if engines.get("mata"):
            stage_event("mata", "berjalan")
            db.commit()
            done = 0
            rows = db.execute(select(Candidate.id).join(
                Evidence, Evidence.candidate_id == Candidate.id).where(
                    Candidate.id.in_(_member_ids(db, operation_id)),
                    Evidence.jenis == "snapshot_html",
                    ~Candidate.id.in_(select(Evidence.candidate_id).where(
                        Evidence.jenis == "mata")))
                .distinct().order_by(Candidate.id)
                .limit(limits["max_mata_per_siklus"])).all()
            for (cid,) in rows:
                cand = db.get(Candidate, cid)
                if cand is not None and mata.analyze_candidate(
                        db, cand, user_id=user_id)["status"] == "selesai":
                    done += 1
            stats["mata_dianalisis"] += done
            stage_event("mata", "selesai", {"dianalisis": done})
            db.commit()
        if stopped():
            return finish_pause()
        if engines.get("lacak"):
            stage_event("lacak_jaring", "berjalan")
            db.commit()
            pending_lacak = _pending_windows(db, operation_id, "lacak_version",
                                              "lacak_pending_version")
            recent = [cid for _mid, cid, _version in pending_lacak]
            for member_id, _cid, attempted in pending_lacak:
                db.execute(update(OperationMember).where(
                    OperationMember.id == member_id).values(
                        lacak_pending_version=attempted))
            db.commit()
            hasil = {"pasangan": 0}
            if recent:
                hasil = lacak.analyze(db, candidate_ids=recent, user_id=user_id)
                for member_id, _cid, version in pending_lacak:
                    db.execute(update(OperationMember).where(
                        OperationMember.id == member_id).values(lacak_version=version))
                checkpoint["lacak_terakhir"] = max(
                    int(checkpoint.get("lacak_terakhir", 0)), max(recent))
                stats["lacak_pasangan"] += int(hasil.get("pasangan", 0))
            stage_event("lacak_jaring", "selesai", {
                "kandidat": len(recent), "pasangan": hasil.get("pasangan", 0)})
            db.commit()
        if stopped():
            return finish_pause()
        if engines.get("pantau"):
            stage_event("pantau", "berjalan")
            db.commit()
            watch_ids = db.scalars(select(pantau.PantauWatch.id).where(
                pantau.PantauWatch.candidate_id.in_(_member_ids(db, operation_id)),
                pantau.PantauWatch.status == "aktif")).all()
            due_result = {"diperiksa": 0}
            if watch_ids:
                due_result = pantau.run_due(
                    db, settings, user_id=user_id,
                    limit=min(limits["max_pemeriksaan_pantau"], len(watch_ids)))
            stats["pantau_diperiksa"] += int(due_result.get("diperiksa", 0))
            stage_event("pantau", "selesai", {
                "diperiksa": due_result.get("diperiksa", 0)})
            db.commit()
        # Sidik/Tilik/Lapor tetap keputusan manusia; operasi hanya melaporkan
        # kesiapan antrean tanpa menyetujui, mengirim, atau membuat laporan.
        member = _member_ids(db, operation_id)
        ringkas = {
            "tilik": db.scalar(select(func.count(TilikRecord.id)).where(
                TilikRecord.candidate_id.in_(member))) or 0,
            "belum_direview": db.scalar(select(func.count(TilikRecord.id)).where(
                TilikRecord.candidate_id.in_(member),
                TilikRecord.status_review == "belum_direview")) or 0,
            "siap_dikirim": db.scalar(select(func.count(TilikRecord.id)).where(
                TilikRecord.candidate_id.in_(member),
                TilikRecord.status_investigasi == "siap_dikirim")) or 0,
            "laporan": db.scalar(select(func.count(ReportItem.id)).where(
                ReportItem.candidate_id.in_(member))) or 0,
        }
        stats["serah_terima"] = ringkas
        stage_event("sidik_tilik_lapor", "menunggu_manusia", ringkas)
        db.commit()
        checkpoint["terakhir"] = utcnow().isoformat()
        stats["aktual"] = _stats(db, operation_id)
        if op.status in ("dijeda", "dihentikan", "selesai"):
            return finish_pause()
        fence()
        if op.status != "berjalan":
            return finish_pause()
        if not _finish_cycle(db, operation_id, token, checkpoint, stats):
            raise OperationError("lease siklus diambil alih")
        db.expire(op)
        _event(db, op, "siklus", "selesai", {"siklus": cycle, **stats})
        db.commit()
        return {"operation": serialize(op), "siklus": cycle}
    except Exception as e:  # noqa: BLE001
        db.rollback()
        message = f"{type(e).__name__}: {e}"[:2000]
        if _owned_update(db, operation_id, token):
            db.refresh(op)
            if op.status != "berjalan":
                return finish_pause()
            if not _owned_update(db, operation_id, token,
                                 claim_token="", checkpoint=json.dumps(checkpoint),
                                 stats=json.dumps(stats), status=(
                                     "gagal" if op.status == "berjalan"
                                     else op.status),
                                 error=message, finished_at=utcnow()):
                db.rollback()
                raise OperationError("lease siklus diambil alih")
            db.refresh(op)
            op.status = "gagal"
            op.error = message
            op.finished_at = utcnow()
            _event(db, op, "gagal", "gagal", {"error": message})
            audit_fn(db, "operasi", "gagal", subjek=f"op#{op.id}",
                     detail={"error": message}, user_id=user_id)
            db.commit()
        else:
            db.rollback()
        raise OperationError(message) from e
