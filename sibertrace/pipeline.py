"""Mesin pipeline investigasi: klaim atomik, lease/heartbeat, checkpoint, retry.

- Tiap tahap dijalankan dalam SAVEPOINT: kegagalan tahap tidak menyisakan
  perubahan setengah jadi (status job + checkpoint konsisten).
- Klaim job atomik lewat UPDATE bersyarat (status='antrian').
- Lease + heartbeat; job yatim hanya dipulihkan setelah lease kedaluwarsa.
- Retry, cancel, recovery, timeout, failure dipisah jelas.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, time, timedelta

from bs4 import BeautifulSoup
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import mode_lock
from .models import (NON_BLOCKING_STAGES, STAGES, AIAnalysis, Candidate,
                     DomainFact, Evidence, Investigation, Job, RiskScore,
                     ScanResult, SystemSetting, utcnow)
from .nalar import classify, to_json as classification_json
from .rekam import audit as audit_fn

PIPELINE_VERSION = 1

WS_RE = re.compile(r"\s+")


class StageError(RuntimeError):
    """Gagal teknis tahap (bukan hasil: 404/timeout jaringan tetap hasil)."""


class FixtureMissing(StageError):
    pass


def _norm_title(title: str) -> str:
    return WS_RE.sub(" ", (title or "").strip().lower())


def _title_hash(title: str) -> str:
    return hashlib.sha1(_norm_title(title).encode()).hexdigest()[:16]


def load_fixture_index(settings) -> dict[str, dict]:
    with open(settings.fixtures_path, encoding="utf-8") as f:
        sites = json.load(f)["sites"]
    from .urls import normalize_url
    return {normalize_url(s["url"]): s for s in sites}


def _extract_html(html: str, max_text: int):
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.get_text(strip=True) if soup.title else "")
    meta_desc = ""
    if soup.meta:
        for m in soup.meta:
            if m.get("name") == "description":
                meta_desc = m.get("content", "") or ""
    text = soup.get_text(" ", strip=True)[:max_text]
    links = [a.get("href", "") for a in soup.find_all("a", href=True)][:50]
    return title, meta_desc, text, links


def current_mode(db: Session, profile: str = "simulasi") -> str:
    return mode_lock.effective_mode(db, profile)


def run_sisir(db: Session, cand: Candidate, job: Job, settings, fixtures: dict) -> dict:
    """Pemeriksaan konten. Simulasi: fixture lokal; mode nyata: fetch terisolasi."""
    mode = current_mode(db, settings.profile)
    if mode == "simulasi":
        fx = fixtures.get(cand.url_normatif)
        if fx is None:
            raise FixtureMissing(f"fixture tidak ditemukan untuk {cand.url_normatif}")
        if int(fx.get("transient_failures", 0)) > job.attempts:
            raise StageError(f"error transien fixture (percobaan {job.attempts + 1})")
        status = int(fx.get("status", 200))
        headers = fx.get("headers", {})
        html = fx.get("html", "")
        metode = "fixture"
        final_url = cand.url_normatif
    else:
        if not mode_lock.network_allowed(db, settings.profile):
            raise StageError("akses jaringan tidak diizinkan (izin/kill switch)")
        from .ssrf import NetworkBlocked, fetch_guarded, fetch_isolated
        breaker = settings.network_breaker
        try:
            breaker.check()
            if settings.network_isolation:
                res = fetch_isolated(cand.url_normatif, settings.max_response_bytes,
                                     settings.timeout_s, settings.max_redirects,
                                     settings.max_total_seconds,
                                     settings.max_decompress_ratio)
            else:
                res = fetch_guarded(cand.url_normatif, settings.max_response_bytes,
                                    settings.timeout_s, settings.max_redirects,
                                    max_total_seconds=settings.max_total_seconds,
                                     max_decompress_ratio=settings.max_decompress_ratio)
            if res.status >= 500:
                breaker.failure()
            else:
                breaker.success()
        except NetworkBlocked as e:
            if not breaker.opened:
                breaker.failure()
            from .rekam import security_event
            security_event(db, "ssrf_block", {"url": cand.url_normatif, "alasan": str(e)[:300]})
            raise StageError(f"jaringan ditolak: {e}") from e
        status, headers, html, metode, final_url = (
            res.status, res.headers, res.content.decode("utf-8", "replace"), "fetch", res.final_url)
        if status >= 500:
            raise StageError(f"status HTTP {status}")

    title, meta_desc, text, links = _extract_html(html, settings.max_text_chars)
    data = {
        "status": status, "judul": title, "deskripsi": meta_desc, "teks": text,
        "link": links, "final_url": final_url, "metode": metode,
        "headers": {k: v for k, v in list(headers.items())[:20]},
        "diambil_at": utcnow().isoformat(), "ukuran_bytes": len(html.encode()),
    }
    _upsert_scan(db, cand, "sisir", data)
    cand.title_hash = _title_hash(title)
    dom = _domain_by_host(db, cand.host)
    if dom is not None:
        dom.status = "aktif" if status == 200 else ("mati" if status == 404 else "teriksa")
        dom.last_seen = utcnow()
    return data


def run_jejak(db: Session, cand: Candidate, job: Job, settings, fixtures: dict) -> dict:
    """Fakta domain. Simulasi memakai fixture; mode nyata TIDAK memakai fixture."""
    mode = current_mode(db, settings.profile)
    fx = fixtures.get(cand.url_normatif, {}) if mode == "simulasi" else {}
    facts_in = fx.get("domain_facts", {}) if mode == "simulasi" else {}
    domain = _domain_by_host(db, cand.host)
    if domain is None:
        from .models import Domain
        domain = Domain(host=cand.host)
        db.add(domain)
        db.flush()
    saved = []
    for ftype, val in facts_in.items():
        for old in db.scalars(select(DomainFact).where(
                DomainFact.domain_id == domain.id,
                DomainFact.fact_type == ftype,
                DomainFact.sumber == "fixture")).all():
            db.delete(old)
        val_str = json.dumps(val, ensure_ascii=False) if not isinstance(val, str) else val
        db.add(DomainFact(domain_id=domain.id, fact_type=ftype, value=val_str,
                          sumber="fixture", terverifikasi=fx.get("verified", False),
                          catatan="data fixture (simulasi)"))
        saved.append(ftype)
    if not saved:
        existing = db.scalar(select(DomainFact).where(
            DomainFact.domain_id == domain.id, DomainFact.fact_type == "registrasi"))
        if existing is None:
            db.add(DomainFact(domain_id=domain.id, fact_type="registrasi",
                              value="tidak_tersedia", sumber="tidak_ada",
                              terverifikasi=False,
                              catatan="data registrasi tidak tersedia"))
    return {"facts": saved, "mode": mode}


def _ai_daily_tokens(db: Session) -> int:
    start = datetime.combine(utcnow().date(), time.min)
    rows = db.scalars(select(AIAnalysis).where(
        AIAnalysis.created_at >= start)).all()
    return sum((r.token_in or 0) + (r.token_out or 0) for r in rows)


def run_nalar(db: Session, cand: Candidate, job: Job, settings, fixtures: dict) -> dict:
    """Klasifikasi hibrida + (opsional) AI + transisi status mesin."""
    scan = _latest_scan(db, cand, "sisir")
    if scan is None:
        raise StageError("hasil Sisir belum tersedia")
    data = json.loads(scan.data or "{}")
    ai_dict = None

    # Provider dari konfigurasi admin (DB), bukan hanya default env.
    row = db.get(SystemSetting, "ai.provider")
    provider_slug = (row.value if row else settings.ai_default_provider) or "none"
    if provider_slug != "none":
        prov_row = None
        from .models import AIProvider
        prov_row = db.scalar(select(AIProvider).where(AIProvider.slug == provider_slug))
        deterministik = classify(
            title=data.get("judul", ""), meta_desc=data.get("deskripsi", ""),
            text=data.get("teks", ""), host=cand.host, http_status=data.get("status"))
        zona = settings.ai_min_deterministic_score <= deterministik.total \
            <= settings.ai_max_deterministic_score
        budget_ok = _ai_daily_tokens(db) < settings.ai_daily_token_budget
        if prov_row is None or not prov_row.enabled or not prov_row.available:
            ai_dict = {"status": "diabaikan", "provider": provider_slug,
                       "alasan": "provider nonaktif/tidak tersedia"}
        elif not budget_ok:
            ai_dict = {"status": "diabaikan", "provider": provider_slug,
                       "alasan": "anggaran token harian habis"}
        elif not zona:
            ai_dict = {"status": "diabaikan", "provider": provider_slug,
                       "alasan": "skor deterministik di luar zona abu-abu (hemat biaya)"}
        else:
            from .ai import get_provider
            provider = get_provider(provider_slug, settings)
            try:
                res = provider.classify(data.get("judul", ""), data.get("teks", ""),
                                        max_chars=settings.ai_max_chars)
                ai_dict = res.as_dict()
            except Exception as e:  # noqa: BLE001
                ai_dict = {"status": "error", "provider": provider_slug,
                           "alasan": f"error provider: {e}"}
            # ST P1: validasi referensi bukti AI terhadap teks aktual.
            if ai_dict.get("status") == "sukses":
                teks = (data.get("teks") or "").lower()
                valid = [x for x in ai_dict.get("evidence", [])
                         if x and x.lower()[:80] in teks]
                ai_dict["evidence"] = valid
                ai_dict["evidence_valid"] = len(valid)
        db.add(AIAnalysis(
            candidate_id=cand.id, provider=provider_slug,
            model=(ai_dict or {}).get("model", ""), prompt_version="v1",
            input_hash=hashlib.sha256((data.get("teks", "")[:4000]).encode()).hexdigest(),
            status=(ai_dict or {}).get("status", "diabaikan"),
            kategori=(ai_dict or {}).get("kategori"),
            keyakinan=(ai_dict or {}).get("keyakinan"),
            alasan=str((ai_dict or {}).get("alasan", ""))[:1000],
            evidence=json.dumps((ai_dict or {}).get("evidence", []), ensure_ascii=False)[:4000],
            token_in=int((ai_dict or {}).get("token_in", 0) or 0),
            token_out=int((ai_dict or {}).get("token_out", 0) or 0),
            durasi_ms=int((ai_dict or {}).get("durasi_ms", 0) or 0),
        ))
    c = classify(
        title=data.get("judul", ""), meta_desc=data.get("deskripsi", ""),
        text=data.get("teks", ""), host=cand.host, http_status=data.get("status"),
        ai_result=ai_dict, ai_max_adjust=settings.ai_max_adjust,
        ai_confidence_min=settings.ai_confidence_min,
    )
    rs = db.scalar(select(RiskScore).where(
        RiskScore.candidate_id == cand.id, RiskScore.pipeline_version == PIPELINE_VERSION
    ).order_by(RiskScore.id.desc()))
    if rs is None:
        rs = RiskScore(candidate_id=cand.id, pipeline_version=PIPELINE_VERSION)
        db.add(rs)
    rs.kategori = c.kategori
    rs.total = c.total
    rs.komponen = classification_json(c)
    rs.alasan = json.dumps(c.alasan, ensure_ascii=False)
    rs.evidence_ref = json.dumps(c.evidence_ref, ensure_ascii=False)[:4000]
    rs.ai_aktif = c.ai_diterapkan
    if c.kategori not in ("netral",):
        cand.kategori_andaian = c.kategori
    if cand.status == "kandidat_baru":
        cand.status = "menunggu_pemeriksaan"
        db.add(_review_row(cand, "kandidat_baru", "menunggu_pemeriksaan",
                            alasan="pipeline investigasi selesai (otomatis)",
                            catatan=f"kategori={c.kategori} skor={c.total}"))
        audit_fn(db, "pipeline", "transisi_otomatis", subjek=f"cand#{cand.id}",
                 detail={"dari": "kandidat_baru", "ke": "menunggu_pemeriksaan",
                         "kategori": c.kategori, "skor": c.total})
    return {"kategori": c.kategori, "total": c.total, "ai_diterapkan": c.ai_diterapkan}


def run_bukti(db: Session, cand: Candidate, job: Job, settings, fixtures: dict) -> dict:
    """Snapshot bukti + SHA-256 + prioritas + Saring akhir (kemiripan judul)."""
    mode = current_mode(db, settings.profile)
    scan = _latest_scan(db, cand, "sisir")
    data = json.loads(scan.data or "{}") if scan else {}
    teks = data.get("teks", "")
    dibuat = []
    full_text = f"URL: {cand.url_normatif}\nJudul: {data.get('judul', '')}\n\n{teks}"
    stored_text = full_text[:10000]
    h_text = hashlib.sha256(stored_text.encode()).hexdigest()
    if not _evidence_exists(db, cand, "teks"):
        db.add(Evidence(candidate_id=cand.id, jenis="teks",
                        judul=f"Teks publik: {data.get('judul', '')[:160]}",
                        konten_text=stored_text, hash_sha256=h_text,
                        sumber=cand.url_normatif, metode=data.get("metode", "fixture"),
                        pipeline_version=PIPELINE_VERSION,
                        integrity_status="belum_diperiksa",
                        catatan="potongan teks (10.000 karakter pertama)"))
        dibuat.append("teks")
    fx = fixtures.get(cand.url_normatif, {}) if mode == "simulasi" else {}
    html = fx.get("html", "")
    if mode == "simulasi" and not html:
        # Mode nyata snapshot diambil dari data Sisir (teks tidak menyimpan HTML mentah).
        html = data.get("html", "")
    if html and not _evidence_exists(db, cand, "snapshot_html"):
        cand_dir = settings.evidence_dir / f"cand_{cand.id}"
        cand_dir.mkdir(parents=True, exist_ok=True)
        path = cand_dir / "snapshot.html"
        path.write_text(html, encoding="utf-8")
        h_html = hashlib.sha256(path.read_bytes()).hexdigest()
        db.add(Evidence(candidate_id=cand.id, jenis="snapshot_html",
                        judul="Snapshot HTML", konten_path=str(path.resolve()),
                        hash_sha256=h_html, sumber=cand.url_normatif,
                        metode="fixture" if mode == "simulasi" else "fetch",
                        pipeline_version=PIPELINE_VERSION,
                        integrity_status="belum_diperiksa",
                        catatan="tangkapan konten mentah"))
        dibuat.append("snapshot_html")
    if cand.title_hash:
        lain = db.scalar(select(Candidate).where(
            Candidate.title_hash == cand.title_hash, Candidate.id != cand.id))
        if lain is not None and not cand.flag_kemiripan:
            cand.flag_kemiripan = True
            cand.catatan = (cand.catatan + f" [kemiripan judul dengan cand#{lain.id}]").strip()
            audit_fn(db, "saring", "kemiripan_terdeteksi", subjek=f"cand#{cand.id}",
                     detail={"dengan": lain.id, "title_hash": cand.title_hash})
    skor = db.scalar(select(RiskScore).where(RiskScore.candidate_id == cand.id)
                     .order_by(RiskScore.id.desc()))
    risiko = (skor.total / 100.0) if skor else 0.0
    bukti_q = (json.loads(skor.komponen).get("bukti", 0) / 100.0) if skor else 0.0
    n_same_host = db.scalar(select(Candidate.id).where(
        Candidate.host == cand.host, Candidate.id != cand.id).limit(1))
    duplikat_risk = 1.0 if cand.flag_kemiripan else (0.5 if n_same_host else 0.0)
    umur_hari = (utcnow() - cand.created_at).total_seconds() / 86400
    kesegaran = max(0.0, 1.0 - umur_hari / 180.0)
    cand.prioritas = round(0.45 * risiko + 0.25 * bukti_q + 0.20 * (1 - duplikat_risk)
                           + 0.10 * kesegaran, 4)
    return {"dibuat": dibuat, "prioritas": cand.prioritas}


def _review_row(cand: Candidate, dari: str, ke: str, alasan: str = "", catatan: str = ""):
    from .models import Review
    return Review(candidate_id=cand.id, user_id=None, dari_status=dari, ke_status=ke,
                  alasan=alasan, catatan=catatan)


def _domain_by_host(db: Session, host: str):
    from .models import Domain
    return db.scalar(select(Domain).where(Domain.host == host))


def _latest_scan(db: Session, cand: Candidate, stage: str):
    return db.scalar(select(ScanResult).where(
        ScanResult.candidate_id == cand.id, ScanResult.stage == stage
    ).order_by(ScanResult.id.desc()))


def _upsert_scan(db: Session, cand: Candidate, stage: str, data: dict):
    old = _latest_scan(db, cand, stage)
    payload = json.dumps(data, ensure_ascii=False, default=str)
    if old is not None and old.stage == stage:
        old.data = payload
        old.status = "sukses"
        old.selesai = utcnow()
        return
    db.add(ScanResult(candidate_id=cand.id, stage=stage, status="sukses",
                      data=payload, mulai=utcnow(), selesai=utcnow()))


def _evidence_exists(db: Session, cand: Candidate, jenis: str) -> bool:
    return db.scalar(select(Evidence.id).where(
        Evidence.candidate_id == cand.id, Evidence.jenis == jenis)) is not None


_STAGE_FUNCS = {"sisir": run_sisir, "jejak": run_jejak,
                "nalar": run_nalar, "bukti": run_bukti}


# --- Mesin job --------------------------------------------------------------

def ensure_investigation(db: Session, cand: Candidate,
                         pipeline_version: int = PIPELINE_VERSION) -> Investigation:
    inv = db.scalar(select(Investigation).where(Investigation.candidate_id == cand.id))
    if inv is None:
        inv = Investigation(candidate_id=cand.id, pipeline_version=pipeline_version,
                            status="antrian", started_at=utcnow())
        db.add(inv)
        db.flush()
    return inv


def start_pipeline(db: Session, candidate_ids: list[int],
                   pipeline_version: int = PIPELINE_VERSION) -> dict:
    dibuat = 0
    for cid in candidate_ids:
        cand = db.get(Candidate, cid)
        if cand is None or cand.status == "sudah_dilaporkan":
            continue
        inv = ensure_investigation(db, cand, pipeline_version)
        for stage in STAGES:
            exists = db.scalar(select(Job.id).where(
                Job.investigation_id == inv.id, Job.stage == stage,
                Job.pipeline_version == pipeline_version))
            if exists is not None:
                continue
            try:
                with db.begin_nested():
                    db.add(Job(investigation_id=inv.id, candidate_id=cid, stage=stage,
                               pipeline_version=pipeline_version, status="antrian",
                               max_attempts=3))
                    db.flush()
                dibuat += 1
            except IntegrityError:
                pass
        audit_fn(db, "pipeline", "dijalankan", subjek=f"cand#{cid}",
                 detail={"stages": STAGES, "pipeline_version": pipeline_version})
    db.commit()
    return {"jobs_dibuat": dibuat}


_FIXTURE_CACHE: dict[str, dict] = {}


def _fixtures_for(settings) -> dict:
    key = str(settings.fixtures_path)
    if key not in _FIXTURE_CACHE:
        _FIXTURE_CACHE[key] = load_fixture_index(settings)
    return _FIXTURE_CACHE[key]


_TERMINAL = {"selesai", "gagal", "dibatalkan"}


def _maybe_finalize(db: Session, inv: Investigation | None) -> None:
    if inv is None or inv.status in ("selesai", "gagal", "dibatalkan"):
        return
    jobs = list(db.scalars(select(Job).where(Job.investigation_id == inv.id)))
    if not jobs or not all(j.status in _TERMINAL for j in jobs):
        return
    dibatalkan = any(j.status == "dibatalkan" for j in jobs)
    gagal_blok = any(j.status == "gagal" and j.stage not in NON_BLOCKING_STAGES
                     for j in jobs)
    inv.status = "dibatalkan" if dibatalkan else ("gagal" if gagal_blok else "selesai")
    inv.finished_at = utcnow()
    audit_fn(db, "pipeline", "finalisasi", subjek=f"inv#{inv.id}",
             detail={"status": inv.status,
                     "stages": {j.stage: j.status for j in jobs}})


def _claim_next_job(db: Session, worker_id: str, lease_s: int) -> Job | None:
    """Klaim atomik: UPDATE ... WHERE id=:id AND status='antrian'."""
    now = utcnow()
    jid = db.scalar(select(Job.id).where(
        Job.status == "antrian", Job.cancel_requested.is_(False),
        or_(Job.next_retry_at.is_(None), Job.next_retry_at <= now)
    ).order_by(Job.id).limit(1))
    if jid is None:
        return None
    res = db.execute(update(Job).where(Job.id == jid, Job.status == "antrian").values(
        status="berjalan", lease_owner=worker_id,
        lease_until=now + timedelta(seconds=lease_s), heartbeat_at=now, mulai=now))
    db.commit()
    if res.rowcount != 1:
        return None
    return db.get(Job, jid)


def _process_one(db: Session, settings, fixtures: dict, worker_id: str) -> bool:
    job = _claim_next_job(db, worker_id, settings.job_lease_seconds)
    if job is None:
        return False
    jid = job.id
    lease_until = job.lease_until
    ownership = (Job.id == jid, Job.status == "berjalan",
                 Job.lease_owner == worker_id, Job.lease_until == lease_until)
    try:
        with db.begin_nested():
            _STAGE_FUNCS[job.stage](db, db.get(Candidate, job.candidate_id), job,
                                    settings, fixtures)
            with db.no_autoflush:
                result = db.execute(update(Job).where(
                    *ownership, Job.lease_until > utcnow()).values(
                    status=case((Job.cancel_requested.is_(True), "dibatalkan"),
                                else_="selesai"),
                    heartbeat_at=utcnow(), lease_owner=None, lease_until=None,
                    selesai=utcnow(), error=None, next_retry_at=None,
                ).execution_options(synchronize_session=False))
            if result.rowcount != 1:
                raise StageError("lease pekerjaan hilang atau kedaluwarsa")
            db.refresh(job)
            db.flush()
        db.commit()
    except Exception as e:  # noqa: BLE001
        db.rollback()
        # Acquire a fenced write before changing retry state. A stale worker
        # must neither overwrite another owner nor commit its stage writes.
        result = db.execute(update(Job).where(
            *ownership, Job.lease_until > utcnow()).values(
            heartbeat_at=utcnow()).execution_options(synchronize_session=False))
        if result.rowcount != 1:
            db.rollback()
            return True
        job = db.get(Job, jid, populate_existing=True)
        job.attempts += 1
        job.error = f"{type(e).__name__}: {e}"[:2000]
        job.lease_owner = None
        job.lease_until = None
        job.heartbeat_at = utcnow()
        if job.cancel_requested:
            job.status = "dibatalkan"
            job.selesai = utcnow()
            job.next_retry_at = None
        elif job.attempts < job.max_attempts:
            job.status = "antrian"
            job.next_retry_at = utcnow() + timedelta(
                seconds=settings.retry_backoff_s * (2 ** job.attempts))
        else:
            job.status = "gagal"
            job.selesai = utcnow()
        db.commit()
    inv = db.get(Investigation, job.investigation_id)
    if job.status == "selesai":
        _advance(db, job)
    elif job.status == "gagal":
        if job.stage in NON_BLOCKING_STAGES:
            _advance(db, job)  # kegagalan non-blok tidak menghalangi tahap berikutnya
        else:
            for j2 in db.scalars(select(Job).where(
                    Job.investigation_id == inv.id,
                    Job.status.in_(["antrian", "berjalan"]))).all():
                j2.cancel_requested = True
            db.commit()
    _maybe_finalize(db, inv)
    db.commit()
    return True


def process_jobs_once(db: Session, settings, limit: int = 1,
                      worker_id: str | None = None) -> int:
    fixtures = _fixtures_for(settings)
    worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
    processed = 0
    # Pembatalan tertunda untuk job yang belum diklaim.
    for j in db.scalars(select(Job).where(
            Job.cancel_requested.is_(True), Job.status == "antrian")).all():
        j.status = "dibatalkan"
        j.selesai = utcnow()
        db.commit()
        _maybe_finalize(db, db.get(Investigation, j.investigation_id))
        db.commit()
        processed += 1
    for _ in range(max(0, limit)):
        if not _process_one(db, settings, fixtures, worker_id):
            break
        processed += 1
    return processed


def _advance(db: Session, job: Job) -> None:
    inv = db.get(Investigation, job.investigation_id)
    idx = STAGES.index(job.stage)
    if idx + 1 >= len(STAGES):
        return
    next_stage = STAGES[idx + 1]
    should = (job.status == "selesai") or (
        job.status == "gagal" and job.stage in NON_BLOCKING_STAGES)
    if not should:
        return
    existing = db.scalar(select(Job.id).where(
        Job.investigation_id == inv.id, Job.stage == next_stage,
        Job.pipeline_version == job.pipeline_version))
    if existing is None:
        try:
            with db.begin_nested():
                db.add(Job(investigation_id=inv.id, candidate_id=job.candidate_id,
                           stage=next_stage, pipeline_version=job.pipeline_version,
                           status="antrian", max_attempts=3))
                db.flush()
        except IntegrityError:
            pass


def cancel_pipeline(db: Session, candidate_id: int, user_id: int | None = None) -> int:
    inv = db.scalar(select(Investigation).where(Investigation.candidate_id == candidate_id))
    if inv is None:
        return 0
    n = 0
    for j in db.scalars(select(Job).where(Job.investigation_id == inv.id,
                                          Job.status.in_(["antrian", "berjalan"]))).all():
        j.cancel_requested = True
        n += 1
    audit_fn(db, "pipeline", "dibatalkan", subjek=f"cand#{candidate_id}",
             detail={"jobs": n}, user_id=user_id)
    db.commit()
    return n


def recover_orphans(db: Session, now=None) -> int:
    """Pulihkan hanya job berjalan yang lease-nya kedaluwarsa (bukan worker aktif)."""
    now = now or utcnow()
    n = 0
    for j in db.scalars(select(Job).where(
            Job.status == "berjalan",
            or_(Job.lease_until.is_(None), Job.lease_until < now))).all():
        j.status = "antrian"
        j.next_retry_at = None
        j.lease_owner = None
        j.lease_until = None
        n += 1
    if n:
        audit_fn(db, "pipeline", "pemulihan_yatim", subjek="worker",
                 detail={"jobs": n})
        db.commit()
    return n


def worker_loop(app) -> None:
    import asyncio

    worker_id = f"worker-{uuid.uuid4().hex[:8]}"

    async def _loop():
        while True:
            await asyncio.sleep(1.0)
            try:
                with app.state.session_factory() as db:
                    process_jobs_once(db, app.state.settings,
                                      limit=app.state.settings.pipeline_concurrency,
                                      worker_id=worker_id)
            except Exception as e:  # noqa: BLE001
                print(f"[sibertrace] worker error: {e}")

    app.state.worker_task = asyncio.create_task(_loop())
