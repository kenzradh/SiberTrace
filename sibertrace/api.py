"""API SiberTrace (semua modul, satu router modular monolith)."""
from __future__ import annotations

import csv
import io
import json
import os
import resource
import time
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (ALLOWED_TRANSITIONS, ALL_CATEGORIES, CANDIDATE_STATUSES,
                     ILLEGAL_CATEGORIES, OFFICIAL_STATUSES, REPORT_STATUSES,
                     AIAnalysis, AuditLog, Candidate, DomainFact, Evidence,
                     Investigation, Job, Report, ReportItem, Review, RiskScore,
                     ScanResult, SecurityEvent, Source, SystemSetting, User,
                     utcnow)
from .pipeline import (PIPELINE_VERSION, cancel_pipeline, process_jobs_once,
                       start_pipeline)
from .deps import get_db, get_user
from .security import COOKIE_NAME, require_perm, require_user
from .sidik import claim_candidate, release_candidate, transition
from .sources import import_urls
from .urls import dedupe_key, validate_competition_url

router = APIRouter(prefix="/api")


def _latest_risk(db: Session, cand_id: int) -> RiskScore | None:
    return db.scalar(select(RiskScore).where(RiskScore.candidate_id == cand_id)
                     .order_by(RiskScore.id.desc()))


def _evidence_ok(db: Session, cand: Candidate) -> bool:
    return db.scalar(select(Evidence.id).where(Evidence.candidate_id == cand.id)) is not None


# --- Autentikasi -----------------------------------------------------------

@router.post("/auth/login")
def login(request: Request, payload: dict, db: Session = Depends(get_db)):
    from .security import SESSION_TTL
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    user = db.scalar(select(User).where(User.username == username))
    ok = user is not None and user.check_password(password)
    if not ok:
        from .rekam import security_event
        security_event(db, "login_gagal", {"username": username},
                       ip=request.client.host if request.client else None)
        db.commit()
        raise HTTPException(status_code=401, detail="Nama pengguna atau kata sandi salah")
    from .models import Session as SessionRow
    old = db.scalar(select(SessionRow).where(SessionRow.user_id == user.id))
    if old is not None:
        db.delete(old)
    row = SessionRow(id=os.urandom(32).hex(), user_id=user.id,
                     expires_at=utcnow() + SESSION_TTL)
    db.add(row)
    from .rekam import audit
    audit(db, "tameng", "login", subjek=username, user_id=user.id,
          ip=request.client.host if request.client else None)
    db.commit()
    resp = Response(json.dumps({"username": user.username, "role": user.role}))
    resp.media_type = "application/json"
    resp.set_cookie(COOKIE_NAME, row.id, max_age=int(SESSION_TTL.total_seconds()),
                    httponly=True, samesite="lax")
    return resp


@router.post("/auth/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    from .models import Session as SessionRow
    user = require_user(db, request)
    old = db.scalar(select(SessionRow).where(SessionRow.user_id == user.id))
    if old is not None:
        db.delete(old)
    from .rekam import audit
    audit(db, "tameng", "logout", subjek=user.username, user_id=user.id)
    db.commit()
    resp = Response(json.dumps({"logout": True}))
    resp.media_type = "application/json"
    resp.delete_cookie(COOKIE_NAME)
    return resp


@router.get("/auth/me")
def me(user: User = Depends(get_user)):
    return {"username": user.username, "role": user.role}


# --- Kendali ---------------------------------------------------------------

@router.get("/health")
def health(request: Request, db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"ok": True, "versi": "0.1.0"}


@router.get("/kendali/summary")
def kendali_summary(request: Request, db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(Candidate.id))) or 0
    per_status = dict(db.execute(
        select(Candidate.status, func.count(Candidate.id)).group_by(Candidate.status)).all())
    per_kategori = dict(db.execute(
        select(Candidate.kategori_andaian, func.count(Candidate.id))
        .where(Candidate.kategori_andaian.is_not(None)).group_by(Candidate.kategori_andaian)).all())
    per_risiko = {"0-49": 0, "50-74": 0, "75-100": 0}
    for r in db.scalars(select(RiskScore.total)):
        if r >= 75:
            per_risiko["75-100"] += 1
        elif r >= 50:
            per_risiko["50-74"] += 1
        else:
            per_risiko["0-49"] += 1
    n_ilegal = db.scalar(select(func.count(Candidate.id)).where(
        Candidate.status.in_(["terindikasi_ilegal", "menunggu_validasi_manusia",
                              "disetujui_dilaporkan", "sudah_dilaporkan"]))) or 0
    dup = (db.scalar(select(func.count(Candidate.id)).where(Candidate.status == "duplikat")) or 0)
    laporan = dict(db.execute(
        select(Report.status, func.count(Report.id)).group_by(Report.status)).all())
    queue = dict(db.execute(
        select(Job.status, func.count(Job.id)).group_by(Job.status)).all())
    last_ai = db.scalar(select(AIAnalysis).order_by(AIAnalysis.id.desc()))
    mod_kinerja = {}
    for stage in ("sisir", "jejak", "nalar", "bukti"):
        rows = db.execute(select(func.count(Job.id),
                                 func.avg(func.strftime('%s', Job.selesai) -
                                          func.strftime('%s', Job.mulai))).where(
                                     Job.stage == stage, Job.selesai.is_not(None))).all()
        for cnt, avg in rows:
            mod_kinerja[stage] = {"total": cnt, "rata2_s": round(float(avg or 0), 4)}
    aktivitas = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(15)).all()
    mode = db.get(SystemSetting, "mode")
    kill = db.get(SystemSetting, "network_kill_switch")
    jadwal = db.get(SystemSetting, "jadwal.kompetisi")
    rusage = resource.getrusage(resource.RUSAGE_SELF)
    return {
        "mode": mode.value if mode else "simulasi",
        "network_kill_switch": kill.value == "true" if kill else False,
        "kandidat": {"total": total, "per_status": per_status,
                     "per_kategori": per_kategori, "per_risiko": per_risiko,
                     "terindikasi_ilegal": n_ilegal, "duplikat": dup},
        "laporan": {"jumlah": sum(laporan.values()), "per_status": laporan},
        "antrean": queue,
        "ai": {"provider": last_ai.provider if last_ai else None,
               "status_terakhir": last_ai.status if last_ai else None,
               "token": (last_ai.token_in + last_ai.token_out) if last_ai else 0},
        "modul_kinerja": mod_kinerja,
        "sumber_daya": {"rss_mb": round(rusage.ru_maxrss / 1024, 1),
                        "cpu_s": round(rusage.ru_utime + rusage.ru_stime, 2)},
        "aktivitas_terakhir": [{
            "ts": a.ts.isoformat() if a.ts else None, "modul": a.modul, "aksi": a.aksi,
            "subjek": a.subjek} for a in aktivitas],
        "jadwal": json.loads(jadwal.value) if jadwal else None,
    }


# --- Jelajah ---------------------------------------------------------------

@router.get("/jelajah/sources")
def sources_list(db: Session = Depends(get_db), user: User = Depends(get_user)):
    return {"sources": [
        {"id": s.id, "slug": s.slug, "nama": s.nama, "jenis": s.jenis,
         "ketentuan": s.ketentuan, "kuota_harian": s.kuota_harian,
         "used_today": s.used_today, "enabled": s.enabled}
        for s in db.scalars(select(Source)).all()]}


@router.post("/jelajah/sources")
def sources_create(payload: dict, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_perm("jelajah:write"))):
    if payload.get("slug") and db.scalar(select(Source).where(Source.slug == payload["slug"])):
        raise HTTPException(400, "slug sumber sudah ada")
    s = Source(slug=str(payload.get("slug", ""))[:48], nama=str(payload.get("nama", ""))[:128],
               jenis=str(payload.get("jenis", "daftar_resmi"))[:24],
               ketentuan=str(payload.get("ketentuan", ""))[:2000],
               kuota_harian=int(payload.get("kuota_harian", 200)),
               enabled=bool(payload.get("enabled", False)),
               tanggal_periksa_ketentuan=utcnow())
    if not s.slug or not s.nama:
        raise HTTPException(400, "slug dan nama wajib diisi")
    db.add(s)
    from .rekam import audit
    audit(db, "jelajah", "sumber_dibuat", subjek=s.slug, user_id=user.id)
    db.commit()
    return {"id": s.id, "slug": s.slug}


@router.post("/jelajah/sources/{source_id}/enable")
def sources_enable(source_id: int, payload: dict, db: Session = Depends(get_db),
                   user: User = Depends(require_perm("jelajah:write"))):
    s = db.get(Source, source_id)
    if s is None:
        raise HTTPException(404, "sumber tidak ditemukan")
    s.enabled = bool(payload.get("enabled", True))
    if s.enabled and not s.tanggal_periksa_ketentuan:
        raise HTTPException(400, "ketentuan penggunaan sumber belum diperiksa; isi tanggal periksa")
    from .rekam import audit
    audit(db, "jelajah", "sumber_diaktifkan" if s.enabled else "sumber_dimatikan",
          subjek=s.slug, user_id=user.id)
    db.commit()
    return {"id": s.id, "enabled": s.enabled}


@router.post("/jelajah/import")
def jelajah_import(payload: dict, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_perm("jelajah:write"))):
    urls = payload.get("urls") or []
    if not isinstance(urls, list) or len(urls) > 1000:
        raise HTTPException(400, "urls harus daftar maksimal 1000")
    content = payload.get("content")
    if content:
        if len(content) > request.app.state.settings.max_body_bytes:
            raise HTTPException(413, "konten melebihi batas ukuran")
        from .sources import FileSource
        try:
            seeds = FileSource().discover({"content": content,
                                           "format": payload.get("format", "txt")})
        except ValueError as e:
            raise HTTPException(400, str(e))
        urls = [s.url for s in seeds]
    simulasi = db.get(SystemSetting, "mode").value == "simulasi" \
        if db.get(SystemSetting, "mode") else True
    return import_urls(db, urls, source_id=payload.get("source_id"),
                       kategori_andaian=payload.get("kategori_andaian"),
                       catatan=str(payload.get("catatan", ""))[:500],
                       simulasi=simulasi, user_id=user.id,
                       ip=request.client.host if request.client else None)


@router.get("/jelajah/candidates")
def candidates_list(status: str | None = None, kategori: str | None = None,
                    q: str | None = None, page: int = 1, per_page: int = 25,
                    db: Session = Depends(get_db), user: User = Depends(get_user)):
    stmt = select(Candidate)
    if status:
        stmt = stmt.where(Candidate.status == status)
    if kategori:
        stmt = stmt.where(Candidate.kategori_andaian == kategori)
    if q:
        stmt = stmt.where(Candidate.url_normatif.contains(q.lower()))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Candidate.prioritas.desc(), Candidate.id.desc())
                      .offset((max(1, page) - 1) * per_page).limit(min(100, per_page))).all()
    return {"total": total, "page": page, "items": [
        {"id": c.id, "url": c.url_normatif, "host": c.host, "status": c.status,
         "kategori": c.kategori_andaian, "prioritas": c.prioritas,
         "simulasi": c.simulasi, "flag_kemiripan": c.flag_kemiripan,
         "created_at": c.created_at.isoformat() if c.created_at else None}
        for c in rows]}


@router.get("/jelajah/candidates/{candidate_id}")
def candidate_detail(candidate_id: int, db: Session = Depends(get_db),
                     user: User = Depends(get_user)):
    c = db.get(Candidate, candidate_id)
    if c is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    inv = db.scalar(select(Investigation).where(Investigation.candidate_id == c.id))
    jobs = db.scalars(select(Job).where(Job.candidate_id == c.id)).all()
    risk = _latest_risk(db, c.id)
    scans = db.scalars(select(ScanResult).where(ScanResult.candidate_id == c.id)).all()
    evs = db.scalars(select(Evidence).where(Evidence.candidate_id == c.id)).all()
    from .models import Domain
    dom = db.scalar(select(Domain).where(Domain.host == c.host))
    facts = []
    if dom:
        facts = [{"type": f.fact_type, "value": f.value, "sumber": f.sumber,
                  "terverifikasi": f.terverifikasi}
                 for f in db.scalars(select(DomainFact).where(DomainFact.domain_id == dom.id)).all()]
    revs = db.scalars(select(Review).where(Review.candidate_id == c.id)
                      .order_by(Review.id.desc()).limit(20)).all()
    return {
        "candidate": {
            "id": c.id, "url_asli": c.url_asli, "url": c.url_normatif, "host": c.host,
            "path": c.path, "dedupe_key": c.dedupe_key, "status": c.status,
            "kategori": c.kategori_andaian, "prioritas": c.prioritas,
            "simulasi": c.simulasi, "flag_kemiripan": c.flag_kemiripan,
            "catatan": c.catatan, "claimed_by": c.claimed_by,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        },
        "investigation": None if not inv else {
            "status": inv.status, "pipeline_version": inv.pipeline_version,
            "finished_at": inv.finished_at.isoformat() if inv.finished_at else None},
        "jobs": [{"stage": j.stage, "status": j.status, "attempts": j.attempts,
                  "error": j.error,
                  "durasi_s": round((j.selesai - j.mulai).total_seconds(), 3)
                  if j.selesai and j.mulai else None} for j in jobs],
        "risk_score": None if not risk else {
            "kategori": risk.kategori, "total": risk.total,
            "komponen": json.loads(risk.komponen),
            "alasan": json.loads(risk.alasan),
            "evidence_ref": json.loads(risk.evidence_ref),
            "ai_aktif": risk.ai_aktif},
        "scans": [{"stage": s.stage, "status": s.status,
                   "data": json.loads(s.data)[:2000] if s.data else {}} for s in scans],
        "evidence": [{"id": e.id, "jenis": e.jenis, "judul": e.judul,
                      "hash_sha256": e.hash_sha256, "metode": e.metode,
                      "lengkap": e.lengkap} for e in evs],
        "domain_facts": facts,
        "reviews": [{"dari": r.dari_status, "ke": r.ke_status, "alasan": r.alasan,
                     "ts": r.created_at.isoformat() if r.created_at else None}
                    for r in revs],
    }


@router.post("/jelajah/candidates")
def candidate_create(payload: dict, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_perm("jelajah:write"))):
    return jelajah_import({"urls": [payload.get("url", "")],
                           "source_id": payload.get("source_id"),
                           "catatan": payload.get("catatan", "")},
                          db, request, user)


@router.post("/jelajah/candidates/{candidate_id}/pipeline")
def candidate_pipeline(candidate_id: int, db: Session = Depends(get_db),
                       user: User = Depends(require_perm("pipeline:run"))):
    c = db.get(Candidate, candidate_id)
    if c is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    return start_pipeline(db, [candidate_id])


@router.post("/jelajah/candidates/pipeline")
def candidates_pipeline(payload: dict, db: Session = Depends(get_db),
                        user: User = Depends(require_perm("pipeline:run"))):
    ids = payload.get("ids") or []
    if not isinstance(ids, list) or len(ids) > 200:
        raise HTTPException(400, "ids harus daftar maksimal 200")
    return start_pipeline(db, [int(i) for i in ids])


@router.post("/jelajah/candidates/{candidate_id}/cancel")
def candidate_cancel(candidate_id: int, db: Session = Depends(get_db),
                     user: User = Depends(require_perm("pipeline:run"))):
    return {"dibatalkan": cancel_pipeline(db, candidate_id, user_id=user.id)}


@router.get("/jelajah/jobs")
def jobs_list(status: str | None = None, page: int = 1, per_page: int = 50,
              db: Session = Depends(get_db), user: User = Depends(get_user)):
    stmt = select(Job)
    if status:
        stmt = stmt.where(Job.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Job.id.desc()).offset((page - 1) * per_page)
                      .limit(min(200, per_page))).all()
    return {"total": total, "items": [
        {"id": j.id, "candidate_id": j.candidate_id, "stage": j.stage,
         "status": j.status, "attempts": j.attempts, "error": j.error,
         "cancel_requested": j.cancel_requested} for j in rows]}


# --- Sidik -----------------------------------------------------------------

@router.get("/sidik/queue")
def sidik_queue(status: str = "menunggu_pemeriksaan", claimed_by_me: bool = False,
                page: int = 1, per_page: int = 25, db: Session = Depends(get_db),
                user: User = Depends(get_user)):
    stmt = select(Candidate).where(Candidate.status.in_(
        ["menunggu_pemeriksaan", "sedang_dianalisis", "butuh_bukti_tambahan",
         "menunggu_validasi_manusia"]))
    if status:
        stmt = stmt.where(Candidate.status == status)
    if claimed_by_me:
        stmt = stmt.where(Candidate.claimed_by == user.id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Candidate.prioritas.desc()).offset((page - 1) * per_page)
                      .limit(min(100, per_page))).all()
    return {"total": total, "items": [
        {"id": c.id, "url": c.url_normatif, "status": c.status,
         "kategori": c.kategori_andaian, "prioritas": c.prioritas,
         "claimed_by": c.claimed_by,
         "claimed_until": c.claimed_until.isoformat() if c.claimed_until else None}
        for c in rows]}


@router.post("/sidik/{candidate_id}/claim")
def sidik_claim(candidate_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_perm("sidik:review"))):
    c = db.get(Candidate, candidate_id)
    if c is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    try:
        claim_candidate(db, c, user.id)
    except PermissionError as e:
        raise HTTPException(409, str(e))
    db.commit()
    return {"claimed": True, "claimed_until": c.claimed_until.isoformat() if c.claimed_until else None}


@router.post("/sidik/{candidate_id}/release")
def sidik_release(candidate_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_perm("sidik:review"))):
    c = db.get(Candidate, candidate_id)
    if c is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    release_candidate(db, c, user.id)
    db.commit()
    return {"released": True}


@router.post("/sidik/{candidate_id}/transisi")
def sidik_transisi(candidate_id: int, payload: dict, db: Session = Depends(get_db),
                   user: User = Depends(require_perm("sidik:review"))):
    c = db.get(Candidate, candidate_id)
    if c is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    ke = str(payload.get("ke_status", ""))
    alasan = str(payload.get("alasan", ""))
    catatan = str(payload.get("catatan", ""))
    if ke not in CANDIDATE_STATUSES:
        raise HTTPException(400, f"status tidak dikenal: {ke}")
    if ke in ("ditolak", "duplikat", "tidak_cukup_bukti") and not alasan:
        raise HTTPException(400, "alasan wajib untuk status ini")
    if ke == "disetujui_dilaporkan":
        if not _evidence_ok(db, c):
            raise HTTPException(400, "bukti belum lengkap; tidak bisa disetujui")
        if _latest_risk(db, c.id) is None:
            raise HTTPException(400, "skor Nalar belum tersedia; jalankan pipeline dulu")
    ok, err = transition(db, c, ke, alasan=alasan, catatan=catatan, user_id=user.id)
    db.commit()
    if not ok:
        raise HTTPException(400, err)
    return {"status": c.status}


# --- Bukti -----------------------------------------------------------------

@router.get("/bukti")
def bukti_list(candidate_id: int | None = None, db: Session = Depends(get_db),
               user: User = Depends(get_user)):
    stmt = select(Evidence)
    if candidate_id:
        stmt = stmt.where(Evidence.candidate_id == candidate_id)
    rows = db.scalars(stmt.order_by(Evidence.id.desc()).limit(500)).all()
    return {"items": [
        {"id": e.id, "candidate_id": e.candidate_id, "jenis": e.jenis, "judul": e.judul,
         "hash_sha256": e.hash_sha256, "metode": e.metode, "sumber": e.sumber,
         "dikumpulkan_at": e.dikumpulkan_at.isoformat() if e.dikumpulkan_at else None,
         "lengkap": e.lengkap, "catatan": e.catatan} for e in rows]}


@router.post("/bukti/{evidence_id}/verify")
def bukti_verify(evidence_id: int, db: Session = Depends(get_db),
                 user: User = Depends(get_user)):
    import hashlib
    e = db.get(Evidence, evidence_id)
    if e is None:
        raise HTTPException(404, "bukti tidak ditemukan")
    if e.konten_path:
        p = e.konten_path
        if not os.path.isabs(p):
            p = os.path.join(_data_dir(db), p)
        try:
            actual = hashlib.sha256(open(p, "rb").read()).hexdigest()
        except OSError:
            raise HTTPException(404, "berkas bukti tidak ditemukan")
    elif e.konten_text is not None:
        actual = hashlib.sha256(e.konten_text.encode()).hexdigest()
    else:
        return {"lulus": False, "alasan": "tidak ada konten untuk diverifikasi"}
    return {"lulus": actual == e.hash_sha256, "hash_tersimpan": e.hash_sha256,
            "hash_terhitung": actual}


def _data_dir(db: Session) -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# --- Lapor -----------------------------------------------------------------

@router.get("/lapor/reports")
def lapor_list(status: str | None = None, db: Session = Depends(get_db),
               user: User = Depends(get_user)):
    stmt = select(Report)
    if status:
        stmt = stmt.where(Report.status == status)
    rows = db.scalars(stmt.order_by(Report.id.desc()).limit(200)).all()
    return {"items": [
        {"id": r.id, "judul": r.judul, "status": r.status, "status_resmi": r.status_resmi,
         "jumlah_item": len(r.items), "dibuat_at": r.dibuat_at.isoformat() if r.dibuat_at else None,
         "dikirim_at": r.kirim_at.isoformat() if r.kirim_at else None} for r in rows]}


@router.post("/lapor/reports")
def lapor_create(payload: dict, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("lapor:manage"))):
    judul = str(payload.get("judul", "")).strip()
    ids = payload.get("candidate_ids") or []
    if not judul or not isinstance(ids, list) or not ids:
        raise HTTPException(400, "judul dan candidate_ids wajib diisi")
    invalid = []
    clean = []
    for cid in ids:
        c = db.get(Candidate, int(cid))
        if c is None or c.status != "disetujui_dilaporkan":
            invalid.append(cid)
        else:
            clean.append(c)
    if invalid:
        raise HTTPException(400, f"kandidat belum disetujui: {invalid}")
    r = Report(judul=judul[:256], dibuat_oleh=user.id,
               catatan=str(payload.get("catatan", ""))[:2000])
    db.add(r)
    db.flush()
    for i, c in enumerate(clean, start=1):
        if db.scalar(select(ReportItem).where(ReportItem.report_id == r.id,
                                              ReportItem.candidate_id == c.id)):
            continue
        db.add(ReportItem(report_id=r.id, candidate_id=c.id, urutan=i,
                          url=c.url_normatif, catatan=str(payload.get("catatan", ""))[:500]))
    from .rekam import audit
    audit(db, "lapor", "draf_dibuat", subjek=f"report#{r.id}",
          detail={"judul": judul, "items": [c.id for c in clean]}, user_id=user.id)
    db.commit()
    return {"id": r.id, "items": len(clean)}


@router.get("/lapor/reports/{report_id}")
def lapor_detail(report_id: int, db: Session = Depends(get_db),
                 user: User = Depends(get_user)):
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "laporan tidak ditemukan")
    items = []
    for it in r.items:
        c = db.get(Candidate, it.candidate_id)
        risk = _latest_risk(db, it.candidate_id) if c else None
        items.append({
            "urutan": it.urutan, "candidate_id": it.candidate_id, "url": it.url,
            "catatan": it.catatan, "kategori": risk.kategori if risk else None,
            "skor": risk.total if risk else None,
            "dikirim_manual_at": it.dikirim_manual_at.isoformat() if it.dikirim_manual_at else None,
        })
    return {"id": r.id, "judul": r.judul, "status": r.status,
            "status_resmi": r.status_resmi, "alasan_resmi": r.alasan_resmi,
            "catatan": r.catatan, "items": items}


@router.get("/lapor/reports/{report_id}/export")
def lapor_export(report_id: int, format: str = "txt", db: Session = Depends(get_db),
                 user: User = Depends(get_user)):
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "laporan tidak ditemukan")
    rows = []
    for it in sorted(r.items, key=lambda x: x.urutan):
        c = db.get(Candidate, it.candidate_id)
        risk = _latest_risk(db, it.candidate_id) if c else None
        evs = db.scalars(select(Evidence).where(Evidence.candidate_id == it.candidate_id)).all() \
            if c else []
        rows.append({
            "url": it.url, "kategori": risk.kategori if risk else "",
            "skor": risk.total if risk else "",
            "status_kandidat": c.status if c else "",
            "hash_bukti": [e.hash_sha256 for e in evs],
            "catatan": it.catatan or "",
        })
    if format == "json":
        body = json.dumps({"laporan": r.judul, "items": rows}, ensure_ascii=False, indent=2)
        media = "application/json"
    elif format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["url", "kategori", "skor", "status_kandidat",
                                            "hash_bukti", "catatan"])
        w.writeheader()
        for row in rows:
            row = dict(row)
            row["hash_bukti"] = ";".join(row["hash_bukti"])
            w.writerow(row)
        body, media = buf.getvalue(), "text/csv"
    else:
        lines = [f"SIberTRACE — Draf Laporan: {r.judul}",
                 f"Dibuat: {utcnow().isoformat()} (status: {r.status})", ""]
        for i, row in enumerate(rows, 1):
            lines += [f"{i}. {row['url']}",
                      f"   kategori: {row['kategori']} | skor: {row['skor']} | status: {row['status_kandidat']}",
                      f"   bukti sha256: {'; '.join(row['hash_bukti'])}",
                      f"   catatan: {row['catatan']}", ""]
        body, media = "\n".join(lines), "text/plain"
    from .rekam import audit
    audit(db, "lapor", "ekspor", subjek=f"report#{r.id}", detail={"format": format},
          user_id=user.id)
    db.commit()
    return StreamingResponse(io.BytesIO(body.encode()), media_type=media,
                             headers={"Content-Disposition": f'attachment; filename="laporan-{r.id}.{format if format!="txt" else "txt"}"'})


@router.post("/lapor/reports/{report_id}/status")
def lapor_status(report_id: int, payload: dict, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("lapor:manage"))):
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "laporan tidak ditemukan")
    status = payload.get("status")
    if status:
        if status not in REPORT_STATUSES:
            raise HTTPException(400, "status laporan tidak dikenal")
        r.status = status
        if status == "dikirim_manual":
            r.kirim_at = utcnow()
            for it in r.items:
                if it.dikirim_manual_at is None:
                    it.dikirim_manual_at = utcnow()
                c = db.get(Candidate, it.candidate_id)
                if c and c.status == "disetujui_dilaporkan":
                    c.status = "sudah_dilaporkan"
    resmi = payload.get("status_resmi")
    if resmi:
        if resmi not in OFFICIAL_STATUSES:
            raise HTTPException(400, "status resmi tidak dikenal")
        r.status_resmi = resmi
        r.alasan_resmi = str(payload.get("alasan_resmi", ""))[:2000] or None
        r.hasil_verifikasi_diimpor_at = utcnow()
    if payload.get("catatan"):
        r.catatan = str(payload["catatan"])[:2000]
    from .rekam import audit
    audit(db, "lapor", "status_ubah", subjek=f"report#{r.id}",
          detail={"status": r.status, "status_resmi": r.status_resmi}, user_id=user.id)
    db.commit()
    return {"status": r.status, "status_resmi": r.status_resmi}


# --- Rekam -----------------------------------------------------------------

@router.get("/rekam/audit")
def rekam_audit(modul: str | None = None, aksi: str | None = None,
                user_id: int | None = None, page: int = 1, per_page: int = 50,
                db: Session = Depends(get_db), user: User = Depends(get_user)):
    stmt = select(AuditLog)
    if modul:
        stmt = stmt.where(AuditLog.modul == modul)
    if aksi:
        stmt = stmt.where(AuditLog.aksi == aksi)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * per_page)
                      .limit(min(200, per_page))).all()
    return {"total": total, "items": [
        {"id": a.id, "ts": a.ts.isoformat() if a.ts else None, "user_id": a.user_id,
         "modul": a.modul, "aksi": a.aksi, "subjek": a.subjek,
         "detail": json.loads(a.detail) if a.detail else {}} for a in rows]}


@router.get("/rekam/security-events")
def rekam_security(page: int = 1, per_page: int = 50, db: Session = Depends(get_db),
                   user: User = Depends(get_user)):
    rows = db.scalars(select(SecurityEvent).order_by(SecurityEvent.id.desc())
                      .offset((page - 1) * per_page).limit(min(200, per_page))).all()
    return {"items": [{"id": e.id, "ts": e.ts.isoformat() if e.ts else None,
                       "jenis": e.jenis, "ip": e.ip,
                       "detail": json.loads(e.detail) if e.detail else {}} for e in rows]}


# --- Pengaturan & Nalar ----------------------------------------------------

@router.get("/settings")
def settings_list(db: Session = Depends(get_db), user: User = Depends(get_user)):
    return {"settings": {s.key: s.value for s in db.scalars(select(SystemSetting)).all()}}


@router.post("/settings")
def settings_set(payload: dict, db: Session = Depends(get_db),
                 user: User = Depends(get_user)):
    if user.role != "admin":
        raise HTTPException(403, "hanya admin")
    key, value = str(payload.get("key", "")), str(payload.get("value", ""))
    if key in ("mode",):
        if value not in ("simulasi", "investigasi", "kompetisi"):
            raise HTTPException(400, "mode tidak dikenal")
    elif key == "ai.provider":
        if value not in ("none", "echo", "ollama", "deepseek", "netra"):
            raise HTTPException(400, "provider AI tidak dikenal")
    if key == "mode" and value == "kompetisi":
        jadwal = db.get(SystemSetting, "jadwal.kompetisi")
        if not jadwal or "diverifikasi" not in (jadwal.value or ""):
            raise HTTPException(400, "jadwal kompetisi belum diverifikasi; mode kompetisi terkunci")
    row = db.get(SystemSetting, key)
    if row is None:
        db.add(SystemSetting(key=key, value=value))
    else:
        row.value = value
        row.updated_by = user.id
    from .rekam import audit
    audit(db, "settings", "ubah", subjek=key, detail={"value": value[:200]},
          user_id=user.id)
    db.commit()
    return {"key": key, "value": value}


@router.get("/nalar/providers")
def nalar_providers(db: Session = Depends(get_db), user: User = Depends(get_user)):
    from .models import AIProvider
    return {"providers": [
        {"slug": p.slug, "nama": p.nama, "tipe": p.tipe, "model": p.model,
         "enabled": p.enabled, "available": p.available, "catatan": p.catatan}
        for p in db.scalars(select(AIProvider)).all()]}


@router.post("/nalar/providers/{slug}/enable")
def nalar_provider_toggle(slug: str, payload: dict, db: Session = Depends(get_db),
                          user: User = Depends(get_user)):
    from .models import AIProvider
    p = db.scalar(select(AIProvider).where(AIProvider.slug == slug))
    if p is None:
        raise HTTPException(404, "provider tidak ditemukan")
    enabled = bool(payload.get("enabled", True))
    if enabled and not p.available:
        raise HTTPException(400, "provider belum tersedia (belum diverifikasi)")
    p.enabled = enabled
    if enabled and not p.enabled and p.enabled:  # no-op guard
        pass
    if enabled:
        row = db.get(SystemSetting, "ai.provider")
        if row is None:
            db.add(SystemSetting(key="ai.provider", value=slug))
        else:
            row.value = slug
    from .rekam import audit
    audit(db, "nalar", "provider_diubah", subjek=slug, detail={"enabled": enabled},
          user_id=user.id)
    db.commit()
    return {"slug": slug, "enabled": p.enabled}


@router.post("/pipeline/process")
def pipeline_process(payload: dict | None, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_perm("pipeline:run"))):
    """Proses sinkron s.d. N job (untuk mode simulasi / pengujian)."""
    n = int((payload or {}).get("limit", 50))
    return {"diproses": process_jobs_once(db, request.app.state.settings, limit=min(500, n))}
