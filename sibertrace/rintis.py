"""Rintis: penemuan domain publik dari sumber sah, dengan provenance dan checkpoint.

Batas:
- Adapter fixture bersifat sintetis dan selalu boleh dipakai pada profil simulasi.
- Adapter mirror publik hanya membaca salinan lokal yang sudah diizinkan admin.
- Tidak ada koneksi jaringan pada modul ini. Sumber eksternal tetap terkunci
  sampai lisensi/ketentuan dan izin dicatat.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .models import (Candidate, RintisCheck, RintisDomain, RintisRun, Source,
                     SystemSetting, utcnow)
from .rekam import audit as audit_fn
from .urls import normalize_url, validate_competition_url

HOST_RE = re.compile(r"^(?=.{4,255}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Domain pemerintah/pendidikan/infrastruktur bukan target penemuan.
SAFE_SUFFIXES = (".gov", ".mil", ".edu", ".go.id", ".ac.id", ".sch.id", ".or.id",
                 ".web.id", ".ponpes.id")
SECOND_LEVEL = {"co", "ac", "sch", "go", "or", "web", "ponpes", "net", "org", "biz",
                "my", "mil", "edu", "desa"}

class RintisError(RuntimeError):
    pass

class SourceLocked(RintisError):
    pass

class RintisConflict(RintisError):
    pass

@dataclass
class DomainSeed:
    host: str
    registration_date: str | None = None
    source_ref: str = ""
    license: str = ""
    raw: dict = field(default_factory=dict)

@dataclass
class AdapterInfo:
    slug: str
    nama: str
    jenis: str
    verified: bool
    license: str
    catatan: str = ""

class DomainAdapter:
    info: AdapterInfo

    def discover(self, params: dict) -> list[DomainSeed]:
        raise NotImplementedError

class FixtureDomainAdapter(DomainAdapter):
    info = AdapterInfo(
        "fixture_domain", "Dataset domain sintetis", "fixture", True,
        "Data sintetis milik proyek; bukan data registri nyata.",
        "Untuk menguji pipeline tanpa jaringan.")
    BASE = (Path(__file__).parent / "data" / "fixtures").resolve()

    def discover(self, params: dict) -> list[DomainSeed]:
        path = Path(params.get("path") or self.BASE / "domain_sources.json").resolve()
        if path != self.BASE and self.BASE not in path.parents:
            raise RintisError("path fixture harus berada di direktori fixture proyek")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise RintisError(f"fixture domain tidak terbaca: {e}") from e
        items = data.get("domains")
        if not isinstance(items, list):
            raise RintisError("fixture domain harus berisi daftar 'domains'")
        seeds = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("host"), str):
                continue
            seeds.append(DomainSeed(
                host=item["host"],
                registration_date=item.get("registration_date"),
                source_ref=str(item.get("source_ref", "fixture")),
                license=str(item.get("license", self.info.license)),
                raw=item,
            ))
        return seeds

class PublicMirrorAdapter(DomainAdapter):
    """Membaca mirror JSON lokal; bukan scraper dan tidak melakukan request."""
    info = AdapterInfo(
        "public_mirror", "Mirror sumber publik terverifikasi", "mirror", True,
        "Wajib diisi sesuai lisensi sumber; hanya salinan lokal yang diizinkan.",
        "Aktif hanya setelah izin sumber dicatat.")

    def __init__(self, path: str, base_dir: str | None = None):
        self.base_dir = Path(base_dir).resolve() if base_dir else None
        self.path = path or (
            str(self.base_dir / "rintis_mirror.json") if self.base_dir else "")

    def discover(self, params: dict) -> list[DomainSeed]:
        raw = params.get("path") or self.path
        if not raw:
            raise RintisError("path mirror publik belum diatur")
        path = Path(raw).resolve()
        if self.base_dir is not None and path != self.base_dir \
                and self.base_dir not in path.parents:
            raise RintisError("path mirror harus berada di direktori data aplikasi")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise RintisError(f"mirror publik tidak terbaca: {e}") from e
        items = data.get("domains") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise RintisError("mirror publik harus berisi daftar domains")
        seeds = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("host"), str):
                continue
            seeds.append(DomainSeed(
                host=item["host"],
                registration_date=item.get("registration_date"),
                source_ref=str(item.get("source_ref", "")),
                license=str(item.get("license", self.info.license)),
                raw=item,
            ))
        return seeds

ADAPTER_INFO = {FixtureDomainAdapter.info.slug: FixtureDomainAdapter.info,
                PublicMirrorAdapter.info.slug: PublicMirrorAdapter.info}

def _setting_json(db: Session, key: str, default: dict) -> dict:
    row = db.get(SystemSetting, key)
    if row is None:
        return default
    try:
        value = json.loads(row.value or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, dict) else default

def permission_for(db: Session, adapter: str) -> dict:
    raw = _setting_json(db, "rintis.sumber", {})
    item = raw.get(adapter)
    return item if isinstance(item, dict) else {"allowed": False, "verified": False}


def reconcile_sources(db: Session) -> int:
    """Backfill source rows only from explicit, verified permission records."""
    settings = _setting_json(db, "rintis.sumber", {})
    changed = 0
    for adapter, slug in (("public_mirror", "rintis_public"),
                          ("fixture_domain", "rintis_fixture")):
        permission = settings.get(adapter)
        if (not isinstance(permission, dict) or permission.get("allowed") is not True
                or permission.get("verified") is not True):
            continue
        license_text = str(permission.get("license") or "").strip()
        if not license_text:
            continue
        source = db.scalar(select(Source).where(Source.slug == slug))
        if source is None:
            info = ADAPTER_INFO[adapter]
            source = Source(slug=slug, nama=info.nama, jenis=info.jenis, enabled=False)
            db.add(source)
            db.flush()
        note = str(permission.get("catatan") or permission.get("note") or "").strip()
        terms = (license_text + (" — " + note if note else ""))[:2000]
        newly_enabled = not source.enabled
        if newly_enabled or not source.tanggal_periksa_ketentuan or source.ketentuan != terms:
            source.enabled = True
            source.tanggal_periksa_ketentuan = source.tanggal_periksa_ketentuan or utcnow()
            source.ketentuan = terms
            if newly_enabled:
                audit_fn(db, "rintis", "rekonsiliasi_izin_sumber", subjek=slug,
                         detail={"enabled": True})
            changed += 1
    if changed:
        db.commit()
    return changed

def adapter_for(db: Session, slug: str, params: dict,
                base_dir: str | None = None) -> DomainAdapter:
    if slug not in ADAPTER_INFO:
        raise RintisError("adapter Rintis tidak dikenal")
    permission = permission_for(db, slug)
    if slug != "fixture_domain" and not (permission.get("allowed") is True
                                         and permission.get("verified") is True):
        raise SourceLocked(
            f"sumber '{slug}' terkunci: izin dan verifikasi ketentuan belum dicatat")
    if slug == "fixture_domain":
        return FixtureDomainAdapter()
    return PublicMirrorAdapter(str(params.get("path", "")), base_dir=base_dir)

def split_registrable(host: str) -> tuple[str, str]:
    labels = host.split(".")
    if len(labels) < 2:
        return host, ""
    if len(labels) >= 3 and labels[-2] in SECOND_LEVEL:
        return labels[-3], ".".join(labels[-2:])
    return labels[-2], labels[-1]

def _clean_host(raw: str) -> str | None:
    value = (raw or "").strip().lower()
    if not value:
        return None
    if "://" in value:
        value = urlsplit(value).hostname or ""
    else:
        value = value.split("/")[0].split("?")[0].split("#")[0]
    value = value.rstrip(".")
    if value.startswith("www."):
        value = value[4:]
    if not HOST_RE.fullmatch(value):
        return None
    return value

def _valid_registration(value: str | None) -> str | None:
    if not value or not DATE_RE.match(value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.year < 1980 or parsed > utcnow().date():
        return None
    return value

def filter_domain(host: str) -> tuple[bool, str]:
    if not HOST_RE.fullmatch(host):
        return False, "nama domain tidak valid"
    if host in {"localhost", "localhost.localdomain"} or host.endswith(SAFE_SUFFIXES):
        return False, "domain pemerintah/pendidikan/infrastruktur tidak dijadikan target"
    err = validate_competition_url(f"https://{host}")
    if err:
        return False, err
    return True, ""

def _source_id(db: Session, adapter: str) -> int | None:
    slug = "rintis_fixture" if adapter == "fixture_domain" else "rintis_public"
    row = db.scalar(select(Source).where(Source.slug == slug))
    return row.id if row is not None else None

def _run_json(run: RintisRun) -> dict:
    try:
        return json.loads(run.checkpoint or "{}")
    except (TypeError, ValueError):
        return {}

def _write_checkpoint(run: RintisRun) -> None:
    run.heartbeat_at = utcnow()
    run.checkpoint = json.dumps({
        "cursor": run.cursor, "total": run.total, "diterima": run.diterima,
        "ditolak": run.ditolak, "duplikat": run.duplikat,
        "updated_at": utcnow().isoformat(),
    }, ensure_ascii=False)

def _record_check(db: Session, run: RintisRun, host: str, status: str, reason: str,
                  seed: DomainSeed, domain: RintisDomain | None) -> None:
    db.add(RintisCheck(
        run_id=run.id, domain_id=domain.id if domain else None, host=host,
        status=status, reason=reason[:512],
        registration_date=_valid_registration(seed.registration_date),
        provenance_source=run.adapter, provenance_ref=seed.source_ref[:512],
        raw=json.dumps(seed.raw, ensure_ascii=False, default=str)[:8000],
    ))

def _accept(db: Session, settings, run: RintisRun, seed: DomainSeed, host: str,
            queue: bool) -> tuple[RintisDomain, int | None, str, str]:
    now = utcnow()
    registration = _valid_registration(seed.registration_date)
    domain = db.scalar(select(RintisDomain).where(RintisDomain.host == host))
    created = domain is None
    if domain is None:
        label, tld = split_registrable(host)
        domain = RintisDomain(
            host=host, registrable=label, tld=tld,
            registration_date=registration, first_seen=now, last_seen=now,
            status="diterima", provenance_source=run.adapter,
            provenance_ref=seed.source_ref[:512],
            provenance_license=seed.license[:256], last_run_id=run.id,
        )
        db.add(domain)
        db.flush()
    else:
        domain.last_seen = now
        domain.last_run_id = run.id
        if registration and not domain.registration_date:
            domain.registration_date = registration
        if seed.source_ref:
            domain.provenance_ref = seed.source_ref[:512]
        if seed.license:
            domain.provenance_license = seed.license[:256]

    candidate_id = None
    existing = db.scalar(select(Candidate).where(
        Candidate.host == host).order_by(Candidate.id))
    outcome, reason = "diterima", "domain baru masuk bank kandidat"
    if existing is not None:
        domain.candidate_id = existing.id
        candidate_id = existing.id
        outcome, reason = "duplikat", "kandidat sudah ada di bank kandidat"
    else:
        from .sources import import_urls
        result = import_urls(
            db, [f"https://{host}"], source_id=_source_id(db, run.adapter),
            catatan=f"rintis:{run.adapter}:{seed.source_ref}"[:500],
            simulasi=(run.mode == "simulasi"), user_id=run.user_id,
            profile=settings.profile, commit=False)
        item = next((r for r in result["hasil"] if r.get("status") == "dibuat"), None)
        if item is not None:
            candidate_id = item["candidate_id"]
            domain.candidate_id = candidate_id
            domain.status = "diterima"
        else:
            detail = result["hasil"][0] if result["hasil"] else {}
            status = detail.get("status", "invalid")
            outcome = "duplikat" if status == "duplikat" else "ditolak"
            reason = str(detail.get("error") or (
                "kandidat sudah ada di bank kandidat"
                if outcome == "duplikat" else "impor domain ditolak"))
            domain.status = outcome
    if created:
        db.flush()
    if queue and candidate_id is not None:
        from .pipeline import start_pipeline
        # Satu transaksi per item: commit di sini akan memutus cursor/check dari
        # kandidat dan membuat resume melewati item yang belum tercatat.
        start_pipeline(db, [candidate_id], commit=False)
    return domain, candidate_id, outcome, reason

def _process(db: Session, settings, run: RintisRun, adapter: DomainAdapter,
             queue: bool) -> dict:
    params = json.loads(run.params or "{}")
    try:
        seeds = adapter.discover(params)
    except (RintisError, OSError, ValueError) as e:
        run.status = "gagal"
        run.error = str(e)[:2000]
        run.finished_at = utcnow()
        _write_checkpoint(run)
        audit_fn(db, "rintis", "gagal", subjek=f"run#{run.id}",
                 detail={"error": run.error}, user_id=run.user_id)
        db.commit()
        return {"run_id": run.id, "status": run.status, "error": run.error}
    run.total = len(seeds)
    offset = params.get("offset", 0)
    if type(offset) is not int or offset < 0:
        offset = 0
    window = seeds[offset:]
    limit = params.get("max")
    if type(limit) is int and limit == 0:
        window = []
    if type(limit) is int and limit > 0:
        window = window[:limit]
    if run.cursor < offset:
        run.cursor = offset
    db.flush()
    accepted_ids: list[int] = []
    try:
        accepted_ids = [int(x) for x in json.loads(run.candidate_ids or "[]")]
    except (TypeError, ValueError):
        accepted_ids = []
    for index in range(max(offset, run.cursor), offset + len(window)):
        db.refresh(run)
        if run.status == "dijeda":
            run.candidate_ids = json.dumps(accepted_ids)
            _write_checkpoint(run)
            audit_fn(db, "rintis", "dijeda", subjek=f"run#{run.id}",
                     detail={"cursor": run.cursor}, user_id=run.user_id)
            db.commit()
            return {"run_id": run.id, "status": run.status, "cursor": run.cursor}
        seed = window[index - offset]
        diterima_sebelum = list(accepted_ids)
        try:
            host = _clean_host(seed.host)
            run.heartbeat_at = utcnow()
            run.cursor = index + 1
            if host is None:
                run.ditolak += 1
                _record_check(db, run, (seed.host or "")[:255], "ditolak",
                              "host tidak valid", seed, None)
                _write_checkpoint(run)
                db.commit()
                continue
            ok, reason = filter_domain(host)
            if not ok:
                run.ditolak += 1
                _record_check(db, run, host, "ditolak", reason, seed, None)
                _write_checkpoint(run)
                db.commit()
                continue
            domain = db.scalar(select(RintisDomain).where(RintisDomain.host == host))
            if domain is not None and domain.candidate_id is not None:
                # Observation tetap dicatat; kandidat tidak diduplikasi.
                domain, candidate_id, _, _ = _accept(
                    db, settings, run, seed, host, queue=False)
                run.duplikat += 1
                _record_check(db, run, host, "duplikat",
                              "domain sudah pernah diterima", seed, domain)
            else:
                domain, candidate_id, outcome, reason = _accept(
                    db, settings, run, seed, host, queue)
                if candidate_id is None:
                    if outcome == "ditolak":
                        run.ditolak += 1
                        _record_check(db, run, host, "ditolak", reason, seed, domain)
                    else:
                        run.duplikat += 1
                        _record_check(db, run, host, "duplikat", reason, seed, domain)
                else:
                    run.diterima += 1
                    if candidate_id not in accepted_ids:
                        accepted_ids.append(candidate_id)
                    _record_check(db, run, host, "diterima", reason, seed, domain)
            # Tulis kumulatif setiap item agar pause eksternal tidak kehilangan
            # kandidat yang sudah diterima sebelum run berhenti.
            run.candidate_ids = json.dumps(accepted_ids)
            _write_checkpoint(run)
            db.commit()
        except Exception as exc:  # noqa: BLE001 - satu item gagal tidak boleh mengunci run
            db.rollback()
            # Kandidat item ini ikut rollback; ID yang sudah terlanjur masuk
            # daftar tidak boleh tertinggal dan menunjuk baris lain saat resume.
            accepted_ids = diterima_sebelum
            run = db.get(RintisRun, run.id)
            run.status = "gagal"
            run.error = f"{type(exc).__name__}: {exc}"[:2000]
            run.cursor = index
            run.candidate_ids = json.dumps(accepted_ids)
            run.finished_at = utcnow()
            _write_checkpoint(run)
            audit_fn(db, "rintis", "gagal_item", subjek=f"run#{run.id}",
                     detail={"cursor": index, "error": run.error},
                     user_id=run.user_id)
            db.commit()
            return {"run_id": run.id, "status": run.status, "error": run.error,
                    "cursor": run.cursor}
    run.candidate_ids = json.dumps(accepted_ids)
    run.status = "selesai"
    run.finished_at = utcnow()
    _write_checkpoint(run)
    audit_fn(db, "rintis", "selesai", subjek=f"run#{run.id}",
             detail={"adapter": run.adapter, "diterima": run.diterima,
                     "duplikat": run.duplikat, "ditolak": run.ditolak,
                     "total": run.total}, user_id=run.user_id)
    db.commit()
    return {"run_id": run.id, "status": run.status, "total": run.total,
            "cursor": run.cursor, "diterima": run.diterima,
            "duplikat": run.duplikat, "ditolak": run.ditolak,
            "candidate_ids": accepted_ids}

def _claim_resume(db: Session, run_id: int, user_id: int | None) -> bool:
    """CAS: hanya satu proses yang boleh melanjutkan run dijeda/gagal."""
    values = {"status": "berjalan", "error": None, "finished_at": None}
    if user_id is not None:
        values["user_id"] = user_id
    claimed = db.execute(
        update(RintisRun).where(
            RintisRun.id == run_id,
            RintisRun.status.in_(("dijeda", "gagal")))
        .values(**values)
        .execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        db.rollback()
        return False
    db.commit()
    return True


def recover_stale_runs(db: Session, *, now: datetime | None = None,
                       stale_seconds: int | None = None) -> int:
    """Mark dead runs failed, preserving checkpoint for explicit resume."""
    now = now or utcnow()
    stale_seconds = 300 if stale_seconds is None else stale_seconds
    if type(stale_seconds) is not int or stale_seconds <= 0:
        raise ValueError("rintis_stale_seconds harus bilangan positif")
    result = db.execute(update(RintisRun).where(
        RintisRun.status == "berjalan",
        (RintisRun.heartbeat_at.is_(None)
         | (RintisRun.heartbeat_at < now - timedelta(seconds=stale_seconds)))
    ).values(status="gagal", error="run terhenti; dilanjutkan manual",
             finished_at=now).execution_options(synchronize_session=False))
    db.commit()
    return int(result.rowcount or 0)

def start_run(db: Session, settings, adapter_slug: str = "fixture_domain",
              params: dict | None = None, user_id: int | None = None,
              queue: bool = True, resume_run_id: int | None = None) -> dict:
    recover_stale_runs(db, stale_seconds=settings.rintis_stale_seconds)
    reconcile_sources(db)
    if resume_run_id is not None:
        run = db.get(RintisRun, resume_run_id)
        if run is None:
            raise RintisConflict("run Rintis tidak ditemukan")
        if run.status not in ("dijeda", "gagal"):
            raise RintisConflict("hanya run dijeda/gagal yang bisa dilanjutkan")
        adapter_slug = run.adapter
        params = json.loads(run.params or "{}")
        if user_id is not None:
            run.user_id = user_id
    if adapter_slug == "fixture_domain" and settings.profile != "simulasi":
        raise RintisError("fixture_domain hanya untuk profil simulasi")
    if resume_run_id is None:
        if adapter_slug not in ADAPTER_INFO:
            raise RintisError("adapter Rintis tidak dikenal")
        run = RintisRun(
            adapter=adapter_slug, mode=settings.profile, status="berjalan",
            params=json.dumps(params or {}, ensure_ascii=False), user_id=user_id,
        )
        db.add(run)
        db.flush()
    adapter = adapter_for(db, adapter_slug, params or {}, settings.data_dir)
    if resume_run_id is not None:
        if not _claim_resume(db, run.id, user_id):
            raise RintisConflict("run sudah dilanjutkan proses lain")
        db.refresh(run)
    audit_fn(db, "rintis", "dimulai", subjek=f"run#{run.id}",
             detail={"adapter": adapter_slug, "cursor": run.cursor},
             user_id=user_id)
    db.commit()
    return _process(db, settings, run, adapter, queue)

def pause_run(db: Session, run_id: int, user_id: int | None = None) -> dict:
    run = db.get(RintisRun, run_id)
    if run is None:
        raise RintisConflict("run Rintis tidak ditemukan")
    if run.status != "berjalan":
        raise RintisConflict("run tidak sedang berjalan")
    run.status = "dijeda"
    _write_checkpoint(run)
    audit_fn(db, "rintis", "dijeda", subjek=f"run#{run.id}", user_id=user_id)
    db.commit()
    return {"run_id": run.id, "status": run.status, "cursor": run.cursor}

def serialize_run(run: RintisRun) -> dict:
    return {
        "id": run.id, "adapter": run.adapter, "mode": run.mode,
        "status": run.status, "cursor": run.cursor, "total": run.total,
        "diterima": run.diterima, "ditolak": run.ditolak,
        "duplikat": run.duplikat, "checkpoint": _run_json(run),
        "candidate_ids": json.loads(run.candidate_ids or "[]"),
        "error": run.error,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }

def serialize_domain(domain: RintisDomain) -> dict:
    return {
        "id": domain.id, "host": domain.host, "registrable": domain.registrable,
        "tld": domain.tld, "registration_date": domain.registration_date,
        "first_seen": domain.first_seen.isoformat() if domain.first_seen else None,
        "last_seen": domain.last_seen.isoformat() if domain.last_seen else None,
        "status": domain.status, "candidate_id": domain.candidate_id,
        "provenance": {"sumber": domain.provenance_source,
                       "ref": domain.provenance_ref,
                       "lisensi": domain.provenance_license},
    }

def list_domains(db: Session, page: int = 1, per_page: int = 50,
                 q: str = "", status: str | None = None) -> dict:
    query = select(RintisDomain)
    if q.strip():
        query = query.where(RintisDomain.host.contains(q.strip()[:255]))
    if status:
        query = query.where(RintisDomain.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = max(1, page)
    per_page = max(1, min(200, per_page))
    rows = db.scalars(query.order_by(RintisDomain.last_seen.desc(), RintisDomain.id)
                      .offset((page - 1) * per_page).limit(per_page)).all()
    return {"total": total, "page": page, "items": [serialize_domain(d) for d in rows]}

def list_runs(db: Session, page: int = 1, per_page: int = 25,
              settings=None) -> dict:
    if settings is not None:
        recover_stale_runs(db, stale_seconds=settings.rintis_stale_seconds)
    query = select(RintisRun).order_by(RintisRun.id.desc())
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = max(1, page)
    per_page = max(1, min(100, per_page))
    rows = db.scalars(query.offset((page - 1) * per_page).limit(per_page)).all()
    return {"total": total, "page": page, "items": [serialize_run(r) for r in rows]}

def history(db: Session, domain_id: int | None = None, run_id: int | None = None,
            page: int = 1, per_page: int = 50) -> dict:
    query = select(RintisCheck)
    if domain_id is not None:
        query = query.where(RintisCheck.domain_id == domain_id)
    if run_id is not None:
        query = query.where(RintisCheck.run_id == run_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = max(1, page)
    per_page = max(1, min(200, per_page))
    rows = db.scalars(query.order_by(RintisCheck.id.desc())
                      .offset((page - 1) * per_page).limit(per_page)).all()
    return {"total": total, "page": page, "items": [{
        "id": c.id, "run_id": c.run_id, "domain_id": c.domain_id, "host": c.host,
        "status": c.status, "reason": c.reason,
        "registration_date": c.registration_date,
        "provenance_source": c.provenance_source,
        "provenance_ref": c.provenance_ref,
        "observed_at": c.observed_at.isoformat() if c.observed_at else None,
    } for c in rows]}

def summary(db: Session) -> dict:
    total = db.scalar(select(func.count(RintisDomain.id))) or 0
    per_status = dict(db.execute(select(RintisDomain.status,
                                        func.count(RintisDomain.id))
                                 .group_by(RintisDomain.status)).all())
    runs = db.scalar(select(func.count(RintisRun.id))) or 0
    return {"domain": total, "per_status": per_status, "run": runs}
