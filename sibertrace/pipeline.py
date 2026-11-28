"""Mesin pipeline investigasi: job, checkpoint, retry, pembatalan, pemulihan.

Tiap tahap satu transaksi (checkpoint atomik). Rerun = upsert (idempoten).
Tahap non-blok (jejak, bukti) tidak menghentikan pipeline bila gagal permanen.
Mode simulasi hanya membaca fixture lokal — tidak ada jaringan.
"""
from __future__ import annotations

import hashlib
import json
import re
import traceback
from datetime import timedelta
from pathlib import Path

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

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


# --- Fixture lokal (pengganti jaringan pada mode simulasi) -----------------

def load_fixture_index(settings) -> dict[str, dict]:
    import json as _json
    with open(settings.fixtures_path, encoding="utf-8") as f:
        sites = _json.load(f)["sites"]
    from .urls import normalize_url
    idx = {}
    for s in sites:
        idx[normalize_url(s["url"])] = s
    return idx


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


# --- Tahapan ---------------------------------------------------------------

def current_mode(db: Session) -> str:
    row = db.get(SystemSetting, "mode")
    return row.value if row else "simulasi"


def run_sisir(db: Session, cand: Candidate, job: Job, settings, fixtures: dict) -> dict:
    """Pemeriksaan konten. Simulasi: fixture lokal; investigasi: fetch_guarded."""
    mode = current_mode(db)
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
        from .ssrf import fetch_guarded
        kill = db.get(SystemSetting, "network_kill_switch")
        if kill and kill.value == "true":
            raise StageError("kill switch jaringan aktif; tidak ada pemeriksaan")
        res = fetch_guarded(cand.url_normatif, settings.max_response_bytes,
                            settings.timeout_s, settings.max_redirects)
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
    # domain status: fakta publik hasil pemeriksaan
    dom = _domain_by_host(db, cand.host)
    if dom is not None:
        dom.status = "aktif" if status == 200 else ("mati" if status == 404 else "teriksa")
        dom.last_seen = utcnow()
    return data


def run_jejak(db: Session, cand: Candidate, job: Job, settings, fixtures: dict) -> dict:
    """Fakta domain dari sumber publik. Simulasi: fixture; selain itu 'tidak_tersedia'."""
    fx = fixtures.get(cand.url_normatif, {})
    facts_in = fx.get("domain_facts", {})
    domain = _domain_by_host(db, cand.host)
    if domain is None:
        from .models import Domain
        domain = Domain(host=cand.host)
        db.add(domain)
        db.flush()
    saved = []
    for ftype, val in facts_in.items():
        # idempoten: ganti fakta lama dengan sumber fixture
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
            DomainFact.domain_id == domain.id, DomainFact.fact_type == "registrasi",
            DomainFact.sumber == "fixture"))
        if existing is None:
            db.add(DomainFact(domain_id=domain.id, fact_type="registrasi",
                              value="tidak_tersedia", sumber="fixture",
                              terverifikasi=False,
                              catatan="data registrasi tidak tersedia pada sumber fixture"))
    return {"facts": saved}


def run_nalar(db: Session, cand: Candidate, job: Job, settings, fixtures: dict) -> dict:
    """Klasifikasi hibrida + (opsional) AI + transisi status mesin."""
    scan = _latest_scan(db, cand, "sisir")
    if scan is None:
        raise StageError("hasil Sisir belum tersedia")
    data = json.loads(scan.data or "{}")
    ai_dict = None
    provider_slug = settings.ai_default_provider or "none"
    if provider_slug != "none":
        from .ai import get_provider
        provider = get_provider(provider_slug, settings)
        try:
            res = provider.classify(data.get("judul", ""), data.get("teks", ""),
                                    max_chars=settings.ai_max_chars)
            ai_dict = res.as_dict()
        except Exception as e:  # noqa: BLE001
            ai_dict = {"status": "error", "provider": provider_slug,
                       "alasan": f"error provider: {e}"}
        db.add(AIAnalysis(
            candidate_id=cand.id, provider=provider_slug,
            model=ai_dict.get("model", ""), prompt_version="v1",
            input_hash=hashlib.sha256((data.get("teks", "")[:4000]).encode()).hexdigest(),
            status=ai_dict.get("status", "error"), kategori=ai_dict.get("kategori"),
            keyakinan=ai_dict.get("keyakinan"), alasan=ai_dict.get("alasan", "")[:1000],
            evidence=json.dumps(ai_dict.get("evidence", []), ensure_ascii=False)[:4000],
            token_in=ai_dict.get("token_in", 0), token_out=ai_dict.get("token_out", 0),
            durasi_ms=ai_dict.get("durasi_ms", 0),
        ))
    c = classify(
        title=data.get("judul", ""), meta_desc=data.get("deskripsi", ""),
        text=data.get("teks", ""), host=cand.host, http_status=data.get("status"),
        ai_result=ai_dict, ai_max_adjust=settings.ai_max_adjust,
        ai_confidence_min=settings.ai_confidence_min,
    )
    # Upsert RiskScore (idempoten: rerun tahap sama mengganti, bukan menambah)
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
    # Transisi mesin: kandidat_baru -> menunggu_pemeriksaan (bukan keputusan manusia)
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
    scan = _latest_scan(db, cand, "sisir")
    data = json.loads(scan.data or "{}") if scan else {}
    teks = data.get("teks", "")
    dibuat = []
    # 1) bukti teks
    full_text = f"URL: {cand.url_normatif}\nJudul: {data.get('judul', '')}\n\n{teks}"
    h_text = hashlib.sha256(full_text.encode()).hexdigest()
    if not _evidence_exists(db, cand, "teks"):
        db.add(Evidence(candidate_id=cand.id, jenis="teks",
                        judul=f"Teks publik: {data.get('judul', '')[:160]}",
                        konten_text=full_text[:10000], hash_sha256=h_text,
                        sumber=cand.url_normatif, metode=data.get("metode", "fixture"),
                        catatan="potongan teks (10.000 karakter pertama)"))
        dibuat.append("teks")
    # 2) snapshot HTML (simpan berkas, hash dari isi berkas)
    fx = fixtures.get(cand.url_normatif, {})
    html = fx.get("html", "")
    if html and not _evidence_exists(db, cand, "snapshot_html"):
        cand_dir = settings.evidence_dir / f"cand_{cand.id}"
        cand_dir.mkdir(parents=True, exist_ok=True)
        path = cand_dir / "snapshot.html"
        path.write_text(html, encoding="utf-8")
        h_html = hashlib.sha256(path.read_bytes()).hexdigest()
        db.add(Evidence(candidate_id=cand.id, jenis="snapshot_html",
                        judul="Snapshot HTML", konten_path=str(path),
                        hash_sha256=h_html, sumber=cand.url_normatif,
                        metode=fx and "fixture" or "fetch",
                        catatan="tangkapan konten mentah"))
        dibuat.append("snapshot_html")
    # 3) Saring akhir: kemiripan judul lintas kandidat
    if cand.title_hash:
        lain = db.scalar(select(Candidate).where(
            Candidate.title_hash == cand.title_hash, Candidate.id != cand.id))
        if lain is not None and not cand.flag_kemiripan:
            cand.flag_kemiripan = True
            cand.catatan = (cand.catatan + f" [kemiripan judul dengan cand#{lain.id}]").strip()
            audit_fn(db, "saring", "kemiripan_terdeteksi", subjek=f"cand#{cand.id}",
                  detail={"dengan": lain.id, "title_hash": cand.title_hash})
    # 4) Prioritas: risiko, kualitas bukti, peluang bukan-duplikat, kesegaran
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
    """Idempoten: tahap rerun mengganti hasil tahap sama (versi pipeline sama)."""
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


_STAGE_FUNCS = {
    "sisir": run_sisir,
    "jejak": run_jejak,
    "nalar": run_nalar,
    "bukti": run_bukti,
}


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
    """Buat job antrian untuk tiap kandidat (idempoten per stage+versi)."""
    dibuat = 0
    for cid in candidate_ids:
        cand = db.get(Candidate, cid)
        if cand is None:
            continue
        if cand.status == "sudah_dilaporkan":
            continue
        inv = ensure_investigation(db, cand, pipeline_version)
        for stage in STAGES:
            exists = db.scalar(select(Job.id).where(
                Job.investigation_id == inv.id, Job.stage == stage,
                Job.pipeline_version == pipeline_version))
            if exists is None:
                db.add(Job(investigation_id=inv.id, candidate_id=cid, stage=stage,
                           pipeline_version=pipeline_version, status="antrian",
                           max_attempts=3))
                dibuat += 1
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


def _maybe_finalize(db: Session, inv: Investigation) -> None:
    """Finalisasi investigasi ketika semua job terminal (idempoten)."""
    if inv.status in ("selesai", "gagal", "dibatalkan"):
        return
    jobs = list(db.scalars(select(Job).where(Job.investigation_id == inv.id)))
    if not all(j.status in _TERMINAL for j in jobs):
        return
    dibatalkan = any(j.status == "dibatalkan" for j in jobs)
    gagal_blok = any(j.status == "gagal" and j.stage not in NON_BLOCKING_STAGES
                     for j in jobs)
    inv.status = "dibatalkan" if dibatalkan else ("gagal" if gagal_blok else "selesai")
    inv.finished_at = utcnow()
    audit_fn(db, "pipeline", "finalisasi", subjek=f"inv#{inv.id}",
             detail={"status": inv.status,
                    "stages": {j.stage: j.status for j in jobs}})


def process_jobs_once(db: Session, settings, limit: int = 1) -> int:
    """Proses s.d. `limit` job antrian (checkpoint per job, satu transaksi).

    Urutan: (1) eksekusi pembatalan tertunda, (2) ambil job siap, (3) jalankan,
    (4) lanjutkan pipeline / finalisasi.
    """
    fixtures = _fixtures_for(settings)
    processed = 0
    for j in db.scalars(select(Job).where(
            Job.cancel_requested.is_(True),
            Job.status.in_(["antrian", "berjalan"]))).all():
        j.status = "dibatalkan"
        j.selesai = utcnow()
        db.commit()
        _maybe_finalize(db, db.get(Investigation, j.investigation_id))
        db.commit()
        processed += 1
    for _ in range(limit):
        now = utcnow()
        job = db.scalar(select(Job).where(
            Job.status == "antrian", Job.cancel_requested.is_(False),
            or_(Job.next_retry_at.is_(None), Job.next_retry_at <= now)
        ).order_by(Job.id))
        if job is None:
            break
        job.status = "berjalan"
        job.mulai = utcnow()
        db.flush()
        try:
            _STAGE_FUNCS[job.stage](db, db.get(Candidate, job.candidate_id), job,
                                    settings, fixtures)
            job.status = "selesai"
            job.selesai = utcnow()
            job.error = None
        except Exception as e:  # noqa: BLE001
            job.attempts += 1
            job.error = f"{type(e).__name__}: {e}"
            if job.attempts < job.max_attempts:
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
        elif job.status == "gagal" and job.stage not in NON_BLOCKING_STAGES:
            for j2 in db.scalars(select(Job).where(
                    Job.investigation_id == inv.id,
                    Job.status.in_(["antrian", "berjalan"]))).all():
                j2.cancel_requested = True
            db.commit()
        _maybe_finalize(db, inv)
        db.commit()
        processed += 1
    return processed


def _advance(db: Session, job: Job) -> None:
    """Teruskan ke tahap berikutnya (idempoten; hanya jika tahap harus lanjut)."""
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
        db.add(Job(investigation_id=inv.id, candidate_id=job.candidate_id,
                   stage=next_stage, pipeline_version=job.pipeline_version,
                   status="antrian", max_attempts=3))

def cancel_pipeline(db: Session, candidate_id: int, user_id: int | None = None) -> int:
    """Set flag pembatalan pada semua job antrian/berjalan kandidat."""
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


def recover_orphans(db: Session) -> int:
    """Pemulihan: job 'berjalan' yatim (proses mati) dikembalikan ke antrian."""
    n = 0
    for j in db.scalars(select(Job).where(Job.status == "berjalan")).all():
        j.status = "antrian"
        j.next_retry_at = None
        n += 1
    if n:
        audit_fn(db, "pipeline", "pemulihan_yatim", subjek="worker",
              detail={"jobs": n})
        db.commit()
    return n


def worker_loop(app) -> None:
    """Loop worker in-process (async)."""
    import asyncio

    async def _loop():
        while True:
            await asyncio.sleep(1.0)
            try:
                with app.state.session_factory() as db:
                    process_jobs_once(db, app.state.settings,
                                      limit=app.state.settings.pipeline_concurrency)
            except Exception as e:  # noqa: BLE001
                print(f"[sibertrace] worker error: {e}")

    app.state.worker_task = asyncio.create_task(_loop())
