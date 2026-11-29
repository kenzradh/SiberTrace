"""API SiberTrace (semua modul, satu router modular monolith)."""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
import resource
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import __version__, integritas, mode_lock, tilik
from .db import begin_immediate
from .deps import get_db, get_user
from .models import (ACTIVE_REPORT_STATUSES, ALLOWED_TRANSITIONS, CANDIDATE_STATUSES,
                     OFFICIAL_STATUSES, REPORT_STATUSES, AIAnalysis, AuditLog,
                     Candidate, DomainFact, Evidence, Investigation, Job, LoginAttemptState, Report,
                     ReportItem, Review, RiskScore, ScanResult, SecurityEvent, Source,
                     SystemSetting, User, utcnow)
from .pipeline import (cancel_pipeline, process_jobs_once, start_pipeline)
from .security import COOKIE_NAME, require_perm, require_user
from .sidik import claim_candidate, release_candidate, transition
from .sources import import_urls
from .urls import validate_competition_url

router = APIRouter(prefix="/api")

LOGIN_LOCKOUT_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 300
LOGIN_LOCKOUT_MAX_SOURCES = 8
DUMMY_PASSWORD_HASH = (
    "pbkdf2$210000$000102030405060708090a0b0c0d0e0f$"
    "3ae9696ae392ab0ffec31beb7e4b4f5f23f7b0ebbb43ee8411f977acc3689263"
)

REPORT_CLAIM_TTL = timedelta(minutes=15)


def _check_dummy_password(password: str) -> bool:
    _, iterations, salt, expected = DUMMY_PASSWORD_HASH.split("$")
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                 bytes.fromhex(salt), int(iterations)).hex()
    return hmac.compare_digest(actual, expected)


def _reject_login(db: Session, username: str, ip: str) -> None:
    from .rekam import security_event
    security_event(db, "login_gagal", {"username": username[:64]}, ip=ip)
    db.commit()
    raise HTTPException(status_code=401, detail="Nama pengguna atau kata sandi salah")


def _latest_risk(db: Session, cand_id: int) -> RiskScore | None:
    return db.scalar(select(RiskScore).where(RiskScore.candidate_id == cand_id)
                     .order_by(RiskScore.id.desc()))


def _mode(req: Request, db: Session) -> str:
    return mode_lock.effective_mode(db, req.app.state.settings.profile)


def _data_dir(req: Request) -> str:
    return req.app.state.settings.data_dir


# --- Autentikasi -----------------------------------------------------------

@router.post("/auth/login")
def login(request: Request, payload: dict, db: Session = Depends(get_db)):
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    ttl = timedelta(seconds=request.app.state.settings.session_ttl_s)
    ip = (request.client.host if request.client else "unknown")[:64]
    user = None
    if len(username) <= 64:
        user = db.scalar(select(User).where(User.username == username))
    if user is None:
        _check_dummy_password(password)
        _reject_login(db, username, ip)

    password_hash = user.password_hash
    ok = user.check_password(password)
    # Keep password hashing outside SQLite's write lock. Recheck credentials inside it.
    begin_immediate(db)
    user = db.get(User, user.id, populate_existing=True)
    if user is None or user.username != username or user.password_hash != password_hash:
        _reject_login(db, username, ip)
    now = utcnow()
    window = timedelta(seconds=LOGIN_LOCKOUT_SECONDS)
    states = list(db.scalars(select(LoginAttemptState).where(
        LoginAttemptState.username == username)))
    state = next((attempt for attempt in states if attempt.ip == ip), None)

    if not ok:
        if any(attempt.locked_until is not None and attempt.locked_until > now
               for attempt in states):
            _reject_login(db, username, ip)
        if state is None:
            if len(states) >= LOGIN_LOCKOUT_MAX_SOURCES:
                evictable = [attempt for attempt in states
                             if attempt.locked_until is None or attempt.locked_until <= now]
                if evictable:
                    oldest = min(evictable, key=lambda attempt: attempt.last_attempt_at)
                    db.delete(oldest)
                    states.remove(oldest)
            if len(states) < LOGIN_LOCKOUT_MAX_SOURCES:
                state = LoginAttemptState(username=username, ip=ip, failures=0)
                db.add(state)
        if state is not None:
            if state.locked_until is not None or (
                    state.last_attempt_at is not None and state.last_attempt_at <= now - window):
                state.failures = 0
                state.locked_until = None
            state.failures += 1
            state.last_attempt_at = now
            if state.failures >= LOGIN_LOCKOUT_ATTEMPTS:
                state.locked_until = now + window
        _reject_login(db, username, ip)

    for attempt in states:
        db.delete(attempt)
    from .models import Session as SessionRow
    old = db.scalar(select(SessionRow).where(SessionRow.user_id == user.id))
    if old is not None:
        db.delete(old)
    row = SessionRow(id=os.urandom(32).hex(), user_id=user.id,
                     expires_at=utcnow() + ttl)
    db.add(row)
    from .rekam import audit
    audit(db, "tameng", "login", subjek=username, user_id=user.id, ip=ip)
    db.commit()
    resp = Response(json.dumps({"username": user.username, "role": user.role}))
    resp.media_type = "application/json"
    resp.set_cookie(COOKIE_NAME, row.id, max_age=int(ttl.total_seconds()),
                    httponly=True, samesite="lax", secure=request.url.scheme == "https")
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
    return {"ok": True, "versi": __version__}


@router.get("/kendali/summary")
def kendali_summary(request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("kendali:read"))):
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
    kill = db.get(SystemSetting, "network_kill_switch")
    jadwal = db.get(SystemSetting, "jadwal.kompetisi")
    rusage = resource.getrusage(resource.RUSAGE_SELF)
    profile = request.app.state.settings.profile
    mode = mode_lock.effective_mode(db, profile)
    tilik_stats = tilik.pantau_ringkasan(db)
    db.commit()
    return {
        "mode": mode,
        "profile": profile,
        "mode_persyaratan": mode_lock.requirements(db, "kompetisi"),
        "network_kill_switch": kill.value != "false" if kill else True,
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
        "tilik": tilik_stats,
    }


# --- Jelajah ---------------------------------------------------------------

@router.get("/jelajah/sources")
def sources_list(db: Session = Depends(get_db),
                 user: User = Depends(require_perm("jelajah:read"))):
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
    profile = request.app.state.settings.profile
    if profile != "simulasi":
        reqs = mode_lock.requirements(db, "investigasi")
        if not reqs["izin_sumber"]:
            raise HTTPException(403, "izin sumber data belum diberikan untuk profil ini")
    urls = payload.get("urls", [])
    if not isinstance(urls, list) or len(urls) > 1000:
        raise HTTPException(400, "urls harus daftar maksimal 1000")
    content = payload.get("content")
    if content is not None and not isinstance(content, str):
        raise HTTPException(400, "content harus berupa teks")
    source_id = payload.get("source_id")
    if source_id is not None and (type(source_id) is not int or source_id <= 0):
        raise HTTPException(400, "source_id harus bilangan bulat positif")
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
    if len(urls) > 1000:
        raise HTTPException(400, "urls harus daftar maksimal 1000")
    begin_immediate(db)
    return import_urls(db, urls, source_id=source_id,
                       kategori_andaian=payload.get("kategori_andaian"),
                       catatan=str(payload.get("catatan", ""))[:500],
                       simulasi=(profile == "simulasi"), user_id=user.id,
                       ip=request.client.host if request.client else None,
                       profile=profile)


@router.get("/jelajah/candidates")
def candidates_list(status: str | None = None, kategori: str | None = None,
                    q: str | None = None, page: int = 1, per_page: int = 25,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_perm("jelajah:read"))):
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
def candidate_detail(candidate_id: int, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_perm("jelajah:read"))):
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
    # P1: pemeriksa dapat membaca konten bukti + alasan klasifikasi.
    scan_rows = []
    for s in scans:
        try:
            data = json.loads(s.data or "{}")
        except json.JSONDecodeError:
            data = {}
        if isinstance(data, dict) and isinstance(data.get("teks"), str):
            data["teks"] = data["teks"][:5000]
        scan_rows.append({"stage": s.stage, "status": s.status, "data": data})
    return {
        "candidate": {
            "id": c.id, "url_asli": c.url_asli, "url": c.url_normatif, "host": c.host,
            "path": c.path, "dedupe_key": c.dedupe_key, "status": c.status,
            "kategori": c.kategori_andaian, "prioritas": c.prioritas,
            "simulasi": c.simulasi, "flag_kemiripan": c.flag_kemiripan,
            "catatan": c.catatan, "claimed_by": c.claimed_by,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "allowed_transitions": sorted(ALLOWED_TRANSITIONS.get(c.status, set())),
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
        "scans": scan_rows,
        "evidence": [{"id": e.id, "jenis": e.jenis, "judul": e.judul,
                      "hash_sha256": e.hash_sha256, "metode": e.metode,
                      "lengkap": e.lengkap, "integrity_status": e.integrity_status,
                      "konten_text": (e.konten_text or "")[:3000]} for e in evs],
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
                          request, db, user)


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
              db: Session = Depends(get_db),
              user: User = Depends(require_perm("jelajah:read"))):
    stmt = select(Job)
    if status:
        stmt = stmt.where(Job.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Job.id.desc()).offset((page - 1) * per_page)
                      .limit(min(200, per_page))).all()
    return {"total": total, "items": [
        {"id": j.id, "candidate_id": j.candidate_id, "stage": j.stage,
         "status": j.status, "attempts": j.attempts, "error": j.error,
         "cancel_requested": j.cancel_requested,
         "lease_owner": j.lease_owner} for j in rows]}


# --- Sidik -----------------------------------------------------------------

@router.get("/sidik/queue")
def sidik_queue(status: str = "menunggu_pemeriksaan", claimed_by_me: bool = False,
                page: int = 1, per_page: int = 25, db: Session = Depends(get_db),
                user: User = Depends(require_perm("sidik:read"))):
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
    begin_immediate(db)
    c = db.get(Candidate, candidate_id)
    if c is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    try:
        claim_candidate(db, c, user.id)
    except PermissionError as e:
        raise HTTPException(409, str(e))
    return {"claimed": True, "claimed_until": c.claimed_until.isoformat() if c.claimed_until else None}


@router.post("/sidik/{candidate_id}/release")
def sidik_release(candidate_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_perm("sidik:review"))):
    begin_immediate(db)
    c = db.get(Candidate, candidate_id)
    if c is None:
        raise HTTPException(404, "kandidat tidak ditemukan")
    try:
        release_candidate(db, c, user.id)
    except PermissionError as e:
        raise HTTPException(409, str(e))
    return {"released": True}


@router.post("/sidik/{candidate_id}/transisi")
def sidik_transisi(candidate_id: int, payload: dict, request: Request,
                   db: Session = Depends(get_db),
                   user: User = Depends(require_perm("sidik:review"))):
    begin_immediate(db)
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
        if _latest_risk(db, c.id) is None:
            raise HTTPException(400, "skor Nalar belum tersedia; jalankan pipeline dulu")
        report = integritas.verify_candidate(db, c, user_id=user.id,
                                             data_dir=_data_dir(request))
        if not report["layak"]:
            db.commit()
            raise HTTPException(400, "bukti tidak layak: " + "; ".join(report["alasan"]))
    ok, err = transition(db, c, ke, alasan=alasan, catatan=catatan, user_id=user.id)
    db.commit()
    if not ok:
        raise HTTPException(400, err)
    return {"status": c.status}


# --- Bukti -----------------------------------------------------------------

@router.get("/bukti")
def bukti_list(candidate_id: int | None = None, db: Session = Depends(get_db),
               user: User = Depends(require_perm("bukti:read"))):
    stmt = select(Evidence)
    if candidate_id:
        stmt = stmt.where(Evidence.candidate_id == candidate_id)
    rows = db.scalars(stmt.order_by(Evidence.id.desc()).limit(500)).all()
    return {"items": [
        {"id": e.id, "candidate_id": e.candidate_id, "jenis": e.jenis, "judul": e.judul,
         "hash_sha256": e.hash_sha256, "metode": e.metode, "sumber": e.sumber,
         "dikumpulkan_at": e.dikumpulkan_at.isoformat() if e.dikumpulkan_at else None,
         "lengkap": e.lengkap, "catatan": e.catatan,
         "integrity_status": e.integrity_status} for e in rows]}


@router.get("/bukti/{evidence_id}")
def bukti_detail(evidence_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("bukti:read"))):
    e = db.get(Evidence, evidence_id)
    if e is None:
        raise HTTPException(404, "bukti tidak ditemukan")
    return {"id": e.id, "candidate_id": e.candidate_id, "jenis": e.jenis,
            "judul": e.judul, "hash_sha256": e.hash_sha256, "metode": e.metode,
            "sumber": e.sumber, "konten_text": e.konten_text,
            "konten_path": e.konten_path, "lengkap": e.lengkap,
            "integrity_status": e.integrity_status}


@router.post("/bukti/{evidence_id}/verify")
def bukti_verify(evidence_id: int, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("bukti:write"))):
    begin_immediate(db)
    e = db.get(Evidence, evidence_id)
    if e is None:
        raise HTTPException(404, "bukti tidak ditemukan")
    res = integritas.verify_evidence(db, e, user_id=user.id,
                                     data_dir=_data_dir(request))
    cand = db.get(Candidate, e.candidate_id)
    if cand is not None and res["status"] != "valid":
        integritas.revoke_if_invalid(db, cand, user_id=user.id,
                                     data_dir=_data_dir(request))
    from .rekam import audit
    audit(db, "bukti", "verifikasi", subjek=f"bukti#{e.id}",
          detail={"status": res["status"]}, user_id=user.id)
    db.commit()
    return {"lulus": res["status"] == "valid", **res}


# --- Lapor -----------------------------------------------------------------

def _active_report_conflicts(db: Session, candidate_ids: list[int],
                             exclude_report_id: int | None = None) -> list[int]:
    stmt = select(ReportItem.candidate_id).join(Report).where(
        ReportItem.candidate_id.in_(candidate_ids),
        ReportItem.active_claim.is_(True),
        Report.status.in_(ACTIVE_REPORT_STATUSES))
    if exclude_report_id:
        stmt = stmt.where(Report.id != exclude_report_id)
    return [x for x in db.scalars(stmt).all()]


def _validate_report(db: Session, r: Report, request: Request, user: User,
                     *, sending: bool = False) -> None:
    reasons = []
    allowed = {"disetujui_dilaporkan"}
    if r.status in ("dikirim_manual", "tutup"):
        allowed.add("sudah_dilaporkan")
    if not r.items:
        reasons.append("laporan tidak memiliki item")
    for it in r.items:
        c = db.get(Candidate, it.candidate_id)
        if c is None:
            reasons.append(f"kandidat#{it.candidate_id} tidak ditemukan")
            continue
        if c.status not in allowed:
            reasons.append(f"kandidat#{c.id} belum disetujui/tidak layak")
        if c.simulasi and request.app.state.settings.profile != "simulasi":
            reasons.append(f"kandidat#{c.id} simulasi tidak sesuai profil")
        if sending and not it.active_claim:
            reasons.append(f"kandidat#{c.id} tidak memiliki klaim laporan aktif")
        check = integritas.verify_candidate(db, c, user_id=user.id,
                                            data_dir=_data_dir(request))
        if not check["layak"]:
            integritas.revoke_if_invalid(db, c, user_id=user.id,
                                         data_dir=_data_dir(request))
            reasons.extend(f"kandidat#{c.id}: {reason}" for reason in check["alasan"])
    if reasons:
        from .rekam import audit
        audit(db, "lapor", "kirim_ditolak" if sending else "ekspor_ditolak",
              subjek=f"report#{r.id}", detail={"alasan": reasons}, user_id=user.id)
        # Persist integrity checks/revocations, never partial report/send changes.
        db.commit()
        raise HTTPException(409, "; ".join(reasons))


@router.get("/lapor/reports")
def lapor_list(status: str | None = None, db: Session = Depends(get_db),
               user: User = Depends(require_perm("lapor:read"))):
    stmt = select(Report)
    if status:
        stmt = stmt.where(Report.status == status)
    rows = db.scalars(stmt.order_by(Report.id.desc()).limit(200)).all()
    return {"items": [
        {"id": r.id, "judul": r.judul, "status": r.status, "status_resmi": r.status_resmi,
         "jumlah_item": len(r.items), "claimed_by": r.claimed_by,
         "dibuat_at": r.dibuat_at.isoformat() if r.dibuat_at else None,
          "dikirim_at": r.dikirim_at.isoformat() if r.dikirim_at else None} for r in rows]}


@router.post("/lapor/reports")
def lapor_create(payload: dict, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("lapor:manage"))):
    begin_immediate(db)
    profile = request.app.state.settings.profile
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
        elif c.simulasi and profile != "simulasi":
            invalid.append(cid)
        else:
            clean.append(c)
    if invalid:
        raise HTTPException(400, f"kandidat belum disetujui/tidak layak: {invalid}")
    clean_ids = [c.id for c in clean]
    conflicts = _active_report_conflicts(db, clean_ids)
    if conflicts:
        raise HTTPException(409, f"kandidat sudah ada di laporan aktif: {conflicts}")
    r = Report(judul=judul[:256], dibuat_oleh=user.id,
               catatan=str(payload.get("catatan", ""))[:2000])
    db.add(r)
    try:
        db.flush()
        for i, c in enumerate(clean, start=1):
            db.add(ReportItem(report_id=r.id, candidate_id=c.id, urutan=i,
                              url=c.url_normatif, active_claim=True,
                              catatan=str(payload.get("catatan", ""))[:500]))
        from .rekam import audit
        audit(db, "lapor", "draf_dibuat", subjek=f"report#{r.id}",
              detail={"judul": judul, "items": clean_ids}, user_id=user.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "kandidat sudah ada di laporan aktif (konflik atomik)")
    return {"id": r.id, "items": len(clean)}


@router.get("/lapor/reports/{report_id}")
def lapor_detail(report_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("lapor:read"))):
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
            "status_resmi": it.status_resmi, "alasan_resmi": it.alasan_resmi,
            "dikirim_manual_at": it.dikirim_manual_at.isoformat() if it.dikirim_manual_at else None,
        })
    return {"id": r.id, "judul": r.judul, "status": r.status,
            "status_resmi": r.status_resmi, "alasan_resmi": r.alasan_resmi,
            "claimed_by": r.claimed_by,
            "claimed_until": r.claimed_until.isoformat() if r.claimed_until else None,
            "catatan": r.catatan, "items": items}


@router.post("/lapor/reports/{report_id}/claim")
def lapor_claim(report_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_perm("lapor:manage"))):
    begin_immediate(db)
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "laporan tidak ditemukan")
    now = utcnow()
    res = db.execute(update(Report).where(
        Report.id == report_id,
        or_(Report.claimed_by.is_(None), Report.claimed_by == user.id,
            Report.claimed_until.is_(None), Report.claimed_until < now),
    ).values(claimed_by=user.id, claimed_until=now + REPORT_CLAIM_TTL))
    db.commit()
    if res.rowcount != 1:
        raise HTTPException(409, "laporan sedang diklaim operator lain")
    db.refresh(r)
    return {"claimed": True, "claimed_until": r.claimed_until.isoformat()}


@router.post("/lapor/reports/{report_id}/release")
def lapor_release(report_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_perm("lapor:manage"))):
    begin_immediate(db)
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "laporan tidak ditemukan")
    if r.claimed_by != user.id:
        raise HTTPException(409, "bukan pemilik klaim laporan")
    r.claimed_by = None
    r.claimed_until = None
    db.commit()
    return {"released": True}


@router.get("/lapor/reports/{report_id}/export")
def lapor_export(report_id: int, request: Request, format: str = "txt",
                 db: Session = Depends(get_db),
                 user: User = Depends(require_perm("lapor:read"))):
    begin_immediate(db)
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "laporan tidak ditemukan")
    _validate_report(db, r, request, user)
    rows = []
    simulasi_any = False
    for it in sorted(r.items, key=lambda x: x.urutan):
        c = db.get(Candidate, it.candidate_id)
        risk = _latest_risk(db, it.candidate_id)
        evs = db.scalars(select(Evidence).where(Evidence.candidate_id == it.candidate_id)).all()
        simulasi_any = simulasi_any or c.simulasi
        rows.append({
            "url": it.url, "kategori": risk.kategori if risk else "",
            "skor": risk.total if risk else "",
            "status_kandidat": c.status,
            "hash_bukti": [e.hash_sha256 for e in evs],
            "catatan": it.catatan or "",
            "simulasi": c.simulasi,
        })
    db.commit()
    prefix = "[SIMULASI] " if simulasi_any else ""
    if format == "json":
        body = json.dumps({"laporan": prefix + r.judul, "simulasi": simulasi_any,
                           "items": rows}, ensure_ascii=False, indent=2)
        media = "application/json"
    elif format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["url", "kategori", "skor", "status_kandidat",
                                            "hash_bukti", "catatan", "simulasi"])
        w.writeheader()
        for row in rows:
            row = dict(row)
            row["hash_bukti"] = ";".join(row["hash_bukti"])
            w.writerow(row)
        body, media = buf.getvalue(), "text/csv"
    else:
        lines = [f"SIBERTRACE — {prefix}Draf Laporan: {r.judul}",
                 f"Dibuat: {utcnow().isoformat()} (status: {r.status})", ""]
        for i, row in enumerate(rows, 1):
            sim = " [SIMULASI]" if row["simulasi"] else ""
            lines += [f"{i}. {row['url']}{sim}",
                      f"   kategori: {row['kategori']} | skor: {row['skor']} | status: {row['status_kandidat']}",
                      f"   bukti sha256: {'; '.join(row['hash_bukti'])}",
                      f"   catatan: {row['catatan']}", ""]
        body, media = "\n".join(lines), "text/plain"
    from .rekam import audit
    audit(db, "lapor", "ekspor", subjek=f"report#{r.id}", detail={"format": format},
          user_id=user.id)
    db.commit()
    return StreamingResponse(io.BytesIO(body.encode()), media_type=media,
                             headers={"Content-Disposition":
                                      f'attachment; filename="laporan-{r.id}.{format if format != "txt" else "txt"}"'})


@router.post("/lapor/reports/{report_id}/status")
def lapor_status(report_id: int, payload: dict, request: Request,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_perm("lapor:manage"))):
    begin_immediate(db)
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "laporan tidak ditemukan")
    status = payload.get("status")
    resmi = payload.get("status_resmi")
    if resmi and resmi not in OFFICIAL_STATUSES:
        raise HTTPException(400, "status resmi tidak dikenal")
    if status:
        if status not in REPORT_STATUSES:
            raise HTTPException(400, "status laporan tidak dikenal")
        if r.status == "tutup" and status != "tutup":
            raise HTTPException(409, "laporan tertutup tidak dapat dibuka kembali")
        if r.status == "dikirim_manual" and status not in ("dikirim_manual", "tutup"):
            raise HTTPException(409, "laporan terkirim tidak dapat diturunkan statusnya")
        if status == "dikirim_manual":
            if (r.claimed_by != user.id or r.claimed_until is None
                    or r.claimed_until <= utcnow()):
                raise HTTPException(409, "klaim aktif milik sendiri wajib; klaim dulu")
            _validate_report(db, r, request, user, sending=True)
            now = utcnow()
            with db.no_autoflush:
                fenced = db.execute(update(Report).where(
                    Report.id == r.id, Report.status == r.status,
                    Report.dikirim_at.is_(None),
                    Report.claimed_by == user.id, Report.claimed_until > now,
                ).values(status=status, dikirim_at=now).execution_options(
                    synchronize_session=False))
            if fenced.rowcount != 1:
                db.rollback()
                raise HTTPException(409, "status atau klaim laporan berubah; klaim ulang")
            db.refresh(r)
        r.status = status
        if status == "dikirim_manual":
            r.dikirim_at = utcnow()
            for it in r.items:
                if it.dikirim_manual_at is None:
                    it.dikirim_manual_at = utcnow()
                c = db.get(Candidate, it.candidate_id)
                if c and c.status == "disetujui_dilaporkan":
                    c.status = "sudah_dilaporkan"
        if status == "tutup":
            for it in r.items:
                it.active_claim = False
            r.claimed_by = None
            r.claimed_until = None
    if resmi:
        r.status_resmi = resmi
        r.alasan_resmi = str(payload.get("alasan_resmi", ""))[:2000] or None
        r.hasil_verifikasi_diimpor_at = utcnow()
        for it in r.items:
            if it.status_resmi is None:
                it.status_resmi = resmi
                it.alasan_resmi = r.alasan_resmi
    if payload.get("catatan"):
        r.catatan = str(payload["catatan"])[:2000]
    from .rekam import audit
    audit(db, "lapor", "status_ubah", subjek=f"report#{r.id}",
          detail={"status": r.status, "status_resmi": r.status_resmi}, user_id=user.id)
    db.commit()
    return {"status": r.status, "status_resmi": r.status_resmi}


@router.post("/lapor/reports/{report_id}/items/{candidate_id}/status")
def lapor_item_status(report_id: int, candidate_id: int, payload: dict,
                      db: Session = Depends(get_db),
                      user: User = Depends(require_perm("lapor:manage"))):
    begin_immediate(db)
    it = db.scalar(select(ReportItem).where(ReportItem.report_id == report_id,
                                            ReportItem.candidate_id == candidate_id))
    if it is None:
        raise HTTPException(404, "item laporan tidak ditemukan")
    resmi = payload.get("status_resmi")
    if resmi not in OFFICIAL_STATUSES:
        raise HTTPException(400, "status resmi tidak dikenal")
    it.status_resmi = resmi
    it.alasan_resmi = str(payload.get("alasan_resmi", ""))[:2000] or None
    from .rekam import audit
    audit(db, "lapor", "status_item_ubah",
          subjek=f"report#{report_id}/cand#{candidate_id}",
          detail={"status_resmi": resmi}, user_id=user.id)
    db.commit()
    return {"status_resmi": it.status_resmi}


# --- Rekam -----------------------------------------------------------------

@router.get("/rekam/audit")
def rekam_audit(modul: str | None = None, aksi: str | None = None,
                user_id: int | None = None, page: int = 1, per_page: int = 50,
                db: Session = Depends(get_db),
                user: User = Depends(require_perm("rekam:read"))):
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
                   user: User = Depends(require_perm("rekam:read"))):
    rows = db.scalars(select(SecurityEvent).order_by(SecurityEvent.id.desc())
                      .offset((page - 1) * per_page).limit(min(200, per_page))).all()
    return {"items": [{"id": e.id, "ts": e.ts.isoformat() if e.ts else None,
                       "jenis": e.jenis, "ip": e.ip,
                       "detail": json.loads(e.detail) if e.detail else {}} for e in rows]}


# --- Pengaturan & Nalar ----------------------------------------------------

@router.get("/settings")
def settings_list(db: Session = Depends(get_db),
                  user: User = Depends(require_perm("settings:read"))):
    return {"settings": {s.key: s.value for s in db.scalars(select(SystemSetting)).all()}}


@router.post("/settings")
def settings_set(payload: dict, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_perm("settings:write"))):
    key, value = str(payload.get("key", "")), str(payload.get("value", ""))
    if key in ("mode", "izin.jaringan", "izin.sumber", "verifikasi.aturan_kompetisi"):
        raise HTTPException(400, "kunci sensitif; gunakan endpoint khusus")
    if key == "ai.provider":
        if value not in ("none", "echo", "ollama", "deepseek", "netra"):
            raise HTTPException(400, "provider AI tidak dikenal")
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


@router.post("/settings/mode")
def settings_mode(payload: dict, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_perm("settings:write"))):
    target = str(payload.get("mode", ""))
    profile = request.app.state.settings.profile
    ok, detail = mode_lock.can_activate(db, profile, target)
    if not ok:
        raise HTTPException(403, f"mode '{target}' terkunci: {detail.get('alasan')}")
    row = db.get(SystemSetting, "mode")
    if row is None:
        db.add(SystemSetting(key="mode", value=target))
    else:
        row.value = target
        row.updated_by = user.id
    from .rekam import audit
    audit(db, "settings", "mode_diubah", subjek=target,
          detail={"checks": detail.get("checks", {})}, user_id=user.id)
    db.commit()
    return {"mode": target, "checks": detail.get("checks", {})}


@router.post("/settings/izin")
def settings_izin(payload: dict, db: Session = Depends(get_db),
                  user: User = Depends(require_perm("settings:write"))):
    jenis = str(payload.get("jenis", ""))
    if jenis not in ("jaringan", "sumber"):
        raise HTTPException(400, "jenis izin harus 'jaringan' atau 'sumber'")
    allowed = payload.get("allowed") is True
    expires_at = payload.get("expires_at")
    scope = mode_lock.parse_scope(payload.get("scope"))
    if allowed:
        if not mode_lock.expiry_ok(expires_at):
            raise HTTPException(400, "expires_at wajib dan harus di masa depan")
        if scope is None or not scope <= set(mode_lock.ALL_MODES) | {"semua"}:
            raise HTTPException(400,
                                "scope izin harus daftar mode yang valid atau 'semua'")
    data = {"allowed": allowed, "allowed_by": user.id,
            "allowed_at": utcnow().isoformat(),
            "catatan": str(payload.get("catatan", ""))[:500]}
    if allowed:
        data["expires_at"] = expires_at
        data["scope"] = sorted(scope)
    key = f"izin.{jenis}"
    row = db.get(SystemSetting, key)
    if row is None:
        db.add(SystemSetting(key=key, value=json.dumps(data), updated_by=user.id))
    else:
        row.value = json.dumps(data)
        row.updated_by = user.id
    from .rekam import audit
    audit(db, "settings", "izin_diubah", subjek=jenis,
          detail={"allowed": allowed}, user_id=user.id)
    db.commit()
    return {key: data}


@router.post("/settings/verifikasi-kompetisi")
def settings_verifikasi(payload: dict, db: Session = Depends(get_db),
                        user: User = Depends(require_perm("settings:write"))):
    verified = payload.get("verified") is True
    sumber = str(payload.get("sumber", "")).strip()
    if verified and not sumber:
        raise HTTPException(400, "sumber verifikasi wajib diisi")
    data = {"verified": verified, "verified_by": user.id,
            "verified_at": utcnow().isoformat(), "sumber": sumber,
            "ringkasan": str(payload.get("ringkasan", ""))[:1000]}
    row = db.get(SystemSetting, "verifikasi.aturan_kompetisi")
    if row is None:
        db.add(SystemSetting(key="verifikasi.aturan_kompetisi",
                             value=json.dumps(data), updated_by=user.id))
    else:
        row.value = json.dumps(data)
        row.updated_by = user.id
    from .rekam import audit
    audit(db, "settings", "verifikasi_aturan_diubah", subjek=sumber,
          detail={"verified": verified}, user_id=user.id)
    db.commit()
    return data



@router.post("/nalar/providers/{slug}/enable")
def nalar_provider_toggle(slug: str, payload: dict, db: Session = Depends(get_db),
                          user: User = Depends(require_perm("settings:write"))):
    from .models import AIProvider
    p = db.scalar(select(AIProvider).where(AIProvider.slug == slug))
    if p is None:
        raise HTTPException(404, "provider tidak ditemukan")
    enabled = payload.get("enabled") is True
    if enabled and not p.available:
        raise HTTPException(400, "provider belum tersedia (belum diverifikasi)")
    p.enabled = enabled
    if enabled:
        row = db.get(SystemSetting, "ai.provider")
        if row is None:
            db.add(SystemSetting(key="ai.provider", value=slug, updated_by=user.id))
        else:
            row.value = slug
            row.updated_by = user.id
    from .rekam import audit
    audit(db, "nalar", "provider_diubah", subjek=slug, detail={"enabled": enabled},
          user_id=user.id)
    db.commit()
    return {"slug": slug, "enabled": p.enabled}


@router.post("/pipeline/process")
def pipeline_process(payload: dict | None, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_perm("pipeline:run"))):
    n = int((payload or {}).get("limit", 50))
    return {"diproses": process_jobs_once(db, request.app.state.settings, limit=min(500, n))}
