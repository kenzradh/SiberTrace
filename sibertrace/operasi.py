"""Satu pusat operasi: Rintis → Impor → Saring → Sisir/Nalar/Mata/Jejak →
Bukti → Lacak/Jaring → Pantau → Sidik/Tilik → Lapor.

Tidak ada bank kandidat kedua dan tidak ada mesin investigasi kedua. Semua
tahap memakai Candidate, Investigation/Job, Evidence, Tilik yang sama.
"""
from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import lacak, mata, pantau, rintis
from .models import (Candidate, Evidence, Investigation, Job, LacakRelation,
                     OperationEvent, OperationRun, Report, RiskScore, ScanResult,
                     TilikRecord, utcnow)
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

def _stats(db: Session) -> dict:
    return {
        "kandidat": db.scalar(select(func.count(Candidate.id))) or 0,
        "investigasi": db.scalar(select(func.count(Investigation.id))) or 0,
        "job_antrian": db.scalar(select(func.count(Job.id)).where(
            Job.status == "antrian")) or 0,
        "job_berjalan": db.scalar(select(func.count(Job.id)).where(
            Job.status == "berjalan")) or 0,
        "job_selesai": db.scalar(select(func.count(Job.id)).where(
            Job.status == "selesai")) or 0,
        "job_gagal": db.scalar(select(func.count(Job.id)).where(
            Job.status == "gagal")) or 0,
        "bukti": db.scalar(select(func.count(Evidence.id))) or 0,
        "risiko": db.scalar(select(func.count(RiskScore.id))) or 0,
        "relasi_lacak": db.scalar(select(func.count(LacakRelation.id))) or 0,
        "tilik": db.scalar(select(func.count(TilikRecord.id))) or 0,
        "laporan": db.scalar(select(func.count(Report.id))) or 0,
        "pantau": pantau.summary(db),
    }

def set_status(db: Session, operation_id: int, status: str,
               user_id: int | None = None) -> dict:
    if status not in {"berjalan", "dijeda", "dihentikan", "draf", "selesai"}:
        raise OperationError("status operasi tidak dikenal")
    op = db.get(OperationRun, operation_id)
    if op is None:
        raise OperationError("operasi tidak ditemukan")
    if op.status == "selesai" and status != "selesai":
        raise OperationError("operasi selesai tidak dapat diubah")
    op.status = status
    if status == "berjalan" and op.started_at is None:
        op.started_at = utcnow()
    if status in ("dihentikan", "selesai"):
        op.finished_at = utcnow()
    _event(db, op, "kendali", status)
    audit_fn(db, "operasi", "kendali", subjek=f"op#{op.id}",
             detail={"status": status}, user_id=user_id)
    db.commit()
    return serialize(op)

def run_cycle(db: Session, settings, operation_id: int,
              user_id: int | None = None) -> dict:
    op = db.get(OperationRun, operation_id)
    if op is None:
        raise OperationError("operasi tidak ditemukan")
    if op.status in ("selesai", "dihentikan"):
        raise OperationError("operasi sudah berhenti")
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
    stats.setdefault("siklus", 0)
    stats["siklus"] = cycle
    stats.setdefault("rintis_diterima", 0)
    stats.setdefault("impor_dibuat", 0)
    stats.setdefault("mata_dianalisis", 0)
    stats.setdefault("lacak_pasangan", 0)
    stats.setdefault("pantau_diperiksa", 0)
    _event(db, op, "mulai", "berjalan", {"siklus": cycle})
    db.commit()

    def stopped() -> bool:
        db.refresh(op)
        return op.status in ("dijeda", "dihentikan")

    def save_progress() -> None:
        op.checkpoint = json.dumps(checkpoint, ensure_ascii=False)
        op.stats = json.dumps(stats, ensure_ascii=False)

    try:
        if engines.get("rintis"):
            _event(db, op, "rintis", "berjalan")
            db.commit()
            hasil = rintis.start_run(
                db, settings, config.get("rintis_adapter", "fixture_domain"),
                params={"max": limits["max_rintis_per_siklus"],
                        "offset": int(checkpoint.get("rintis_terakhir", 0))},
                user_id=user_id, queue=False)
            if hasil.get("status") == "dijeda":
                checkpoint["rintis_terakhir"] = int(hasil.get("cursor", 0))
                save_progress()
                op.status = "dijeda"
                _event(db, op, "rintis", "dijeda", hasil)
                db.commit()
                return _finish_pause(db, op, stats)
            if hasil.get("status") != "selesai":
                status = hasil.get("status", "gagal")
                _event(db, op, "rintis", status, hasil)
                db.commit()
                raise OperationError(
                    f"Rintis gagal: {hasil.get('error') or status}")
            checkpoint["rintis_terakhir"] = int(hasil.get("cursor", 0))
            stats["rintis_diterima"] += int(hasil.get("diterima", 0))
            _event(db, op, "rintis", "selesai", hasil)
            db.commit()
        if stopped():
            save_progress()
            return _finish_pause(db, op, stats)
        if engines.get("impor"):
            urls = config.get("impor_urls") or []
            if urls:
                _event(db, op, "impor", "berjalan", {"urls": len(urls)})
                db.commit()
                hasil = import_urls(
                    db, urls, user_id=user_id,
                    simulasi=(settings.profile == "simulasi"),
                    profile=settings.profile, commit=False)
                stats["impor_dibuat"] += int(hasil["ringkasan"].get("dibuat", 0))
                _event(db, op, "impor", "selesai", hasil["ringkasan"])
                db.commit()
        if stopped():
            save_progress()
            return _finish_pause(db, op, stats)
        if engines.get("pipeline"):
            _event(db, op, "saring_sisir_nalar_jejak_bukti", "berjalan")
            db.commit()
            ids = [cid for cid in db.scalars(select(Candidate.id).where(
                Candidate.id > int(checkpoint.get("kandidat_terakhir", 0)),
                Candidate.status == "kandidat_baru")
                .order_by(Candidate.id).limit(limits["max_kandidat_per_siklus"])).all()]
            if ids:
                start_pipeline(db, ids)
                checkpoint["kandidat_terakhir"] = max(ids)
            processed = process_jobs_once(
                db, settings, limit=limits["max_jobs_per_siklus"],
                worker_id=f"operasi-{op.id}")
            stats["job_diproses_siklus"] = processed
            _event(db, op, "saring_sisir_nalar_jejak_bukti", "selesai",
                   {"kandidat": len(ids), "job": processed})
            db.commit()
        if stopped():
            save_progress()
            return _finish_pause(db, op, stats)
        if engines.get("mata"):
            _event(db, op, "mata", "berjalan")
            db.commit()
            done = 0
            rows = db.execute(select(Candidate.id).join(
                Evidence, Evidence.candidate_id == Candidate.id).where(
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
            _event(db, op, "mata", "selesai", {"dianalisis": done})
            db.commit()
        if stopped():
            save_progress()
            return _finish_pause(db, op, stats)
        if engines.get("lacak"):
            _event(db, op, "lacak_jaring", "berjalan")
            db.commit()
            recent = [cid for cid in db.scalars(select(Candidate.id).where(
                Candidate.id > int(checkpoint.get("lacak_terakhir", 0)))
                .order_by(Candidate.id).limit(limits["max_analisis_lacak"])).all()]
            if recent:
                hasil = lacak.analyze(db, candidate_ids=recent, user_id=user_id)
                checkpoint["lacak_terakhir"] = max(recent)
                stats["lacak_pasangan"] += int(hasil.get("pasangan", 0))
            else:
                hasil = {"pasangan": 0}
            _event(db, op, "lacak_jaring", "selesai", {
                "kandidat": len(recent), "pasangan": hasil.get("pasangan", 0)})
            db.commit()
        if stopped():
            save_progress()
            return _finish_pause(db, op, stats)
        if engines.get("pantau"):
            _event(db, op, "pantau", "berjalan")
            db.commit()
            hasil = pantau.run_due(db, settings, user_id=user_id,
                                   limit=limits["max_pemeriksaan_pantau"])
            stats["pantau_diperiksa"] += int(hasil.get("diperiksa", 0))
            _event(db, op, "pantau", "selesai", {"diperiksa": hasil.get("diperiksa", 0)})
            db.commit()
        # Sidik/Tilik/Lapor tetap keputusan manusia; operasi hanya melaporkan
        # kesiapan antrean tanpa menyetujui, mengirim, atau membuat laporan.
        ringkas = {
            "tilik": db.scalar(select(func.count(TilikRecord.id))) or 0,
            "belum_direview": db.scalar(select(func.count(TilikRecord.id)).where(
                TilikRecord.status_review == "belum_direview")) or 0,
            "siap_dikirim": db.scalar(select(func.count(TilikRecord.id)).where(
                TilikRecord.status_investigasi == "siap_dikirim")) or 0,
            "laporan": db.scalar(select(func.count(Report.id))) or 0,
        }
        stats["serah_terima"] = ringkas
        _event(db, op, "sidik_tilik_lapor", "menunggu_manusia", ringkas)
        db.commit()
        checkpoint["terakhir"] = utcnow().isoformat()
        op.checkpoint = json.dumps(checkpoint, ensure_ascii=False)
        stats["aktual"] = _stats(db)
        op.stats = json.dumps(stats, ensure_ascii=False)
        if op.status == "berjalan":
            op.status = "berjalan"
        _event(db, op, "siklus", "selesai", {"siklus": cycle, **stats})
        db.commit()
        return {"operation": serialize(op), "siklus": cycle}
    except Exception as e:  # noqa: BLE001
        db.rollback()
        op = db.get(OperationRun, operation_id)
        op.checkpoint = json.dumps(checkpoint, ensure_ascii=False)
        op.stats = json.dumps(stats, ensure_ascii=False)
        op.status = "gagal"
        op.error = f"{type(e).__name__}: {e}"[:2000]
        op.finished_at = utcnow()
        _event(db, op, "gagal", "gagal", {"error": op.error})
        audit_fn(db, "operasi", "gagal", subjek=f"op#{op.id}",
                 detail={"error": op.error}, user_id=user_id)
        db.commit()
        raise OperationError(op.error) from e

def _finish_pause(db: Session, op: OperationRun, stats: dict) -> dict:
    stats["aktual"] = _stats(db)
    op.stats = json.dumps(stats, ensure_ascii=False)
    _event(db, op, "dijeda", op.status, {"siklus": stats.get("siklus")})
    db.commit()
    return {"operation": serialize(op), "status": op.status}
