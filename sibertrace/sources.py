"""Jelajah: adapter sumber data (port) + impor kandidat dengan Saring awal.

Adapter adalah port: menambah sumber nyata tidak mengubah inti. Semua sumber
wajib mencatat ketentuan penggunaan & kuota; aktivasi eksplisit oleh pengguna.
"""
from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import AuditLog, Candidate, Domain, Source, TilikObservation, TilikRecord, utcnow
from .rekam import audit as audit_fn
from .tilik import _cand_to_internal
from .urls import dedupe_key, normalize_url, validate_competition_url


@dataclass
class CandidateSeed:
    url: str
    kategori_andaian: str | None = None
    catatan: str = ""


class BaseSourceAdapter:
    """Port adapter sumber data."""
    slug = "base"
    nama = "Base"
    ketentuan = ""

    def discover(self, params: dict) -> list[CandidateSeed]:
        raise NotImplementedError


class ManualSource(BaseSourceAdapter):
    slug, nama, ketentuan = "manual", "Input manual", "Input pengguna; tidak ada pihak ketiga."

    def discover(self, params: dict) -> list[CandidateSeed]:
        return [CandidateSeed(url=u, catatan=params.get("catatan", ""))
                for u in params.get("urls", [])]


class FileSource(BaseSourceAdapter):
    slug, nama = "file", "Impor file (CSV/TXT/JSON)"
    ketentuan = "File milik pengguna; pastikan sumber data di dalamnya sah."

    def discover(self, params: dict) -> list[CandidateSeed]:
        content = params.get("content", "")
        fmt = params.get("format") or "txt"
        if not isinstance(content, str) or not isinstance(fmt, str):
            raise ValueError("konten dan format harus berupa teks")
        fmt = fmt.lower()
        if fmt not in ("txt", "csv", "json"):
            raise ValueError("format harus txt, csv, atau json")
        seeds: list[CandidateSeed] = []
        if fmt == "json":
            try:
                data = json.loads(content)
            except json.JSONDecodeError:
                raise ValueError("JSON tidak valid")
            items = data.get("urls") if isinstance(data, dict) else data
            if not isinstance(items, list):
                raise ValueError("JSON harus berupa daftar URL atau objek urls berisi daftar")
            for it in items:
                if isinstance(it, str):
                    seeds.append(CandidateSeed(url=it))
                elif isinstance(it, dict) and isinstance(it.get("url"), str):
                    seeds.append(CandidateSeed(url=it["url"],
                                               kategori_andaian=it.get("catatan"),
                                                catatan=str(it.get("catatan2") or it.get("note") or "")))
                else:
                    raise ValueError("item JSON harus URL teks atau objek dengan url teks")
        elif fmt == "csv":
            try:
                for row in csv.reader(io.StringIO(content), strict=True):
                    if not row or not row[0].strip() or row[0].lstrip().startswith("#"):
                        continue
                    if len(row) > 2:
                        raise ValueError("CSV hanya menerima kolom URL dan catatan")
                    seeds.append(CandidateSeed(url=row[0].strip(),
                                               catatan=row[1].strip() if len(row) == 2 else ""))
            except csv.Error as e:
                raise ValueError("CSV tidak valid") from e
        else:
            for line in content.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                seeds.append(CandidateSeed(url=line))
        return seeds


class FixtureSource(BaseSourceAdapter):
    slug, nama = "fixture", "Dataset sintetis (simulasi)"
    ketentuan = "Data sintetis untuk pengembangan & pengujian; BUKAN data investigasi nyata."

    def __init__(self, fixtures: list[dict]):
        self.fixtures = fixtures

    def discover(self, params: dict) -> list[CandidateSeed]:
        return [CandidateSeed(url=f["url"],
                              kategori_andaian=f.get("label_hint"),
                              catatan=f.get("notes", "")) for f in self.fixtures]


def load_fixtures(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["sites"]


def get_adapter(slug: str, settings) -> BaseSourceAdapter:
    if slug == "manual":
        return ManualSource()
    if slug == "file":
        return FileSource()
    if slug == "fixture":
        return FixtureSource(load_fixtures(settings.fixtures_path))
    raise ValueError(f"adapter sumber tidak dikenal: {slug}")


def import_urls(db: Session, urls: list[str], source_id: int | None = None,
                kategori_andaian: str | None = None, catatan: str = "",
                simulasi: bool = True, user_id: int | None = None,
                ip: str | None = None, profile: str = "simulasi",
                commit: bool = True) -> dict:
    """Saring awal: validasi + dedupe kunci kompetisi + kuota sumber.

    Hasil per URL: dibuat | duplikat | invalid | kuota_tercapai.
    Idempoten: URL dengan dedupe key yang sama tidak dibuat dua kali.
    """
    source = db.get(Source, source_id) if source_id else None
    hasil: list[dict] = []
    ringkasan = {"dibuat": 0, "duplikat": 0, "invalid": 0, "kuota_tercapai": 0}
    # ST-006: data sintetis tidak boleh masuk ke profil investigasi/kompetisi.
    if simulasi and profile != "simulasi":
        return {"hasil": [], "ringkasan":
                {"dibuat": 0, "duplikat": 0, "invalid": len(urls), "kuota_tercapai": 0},
                "error": "data simulasi ditolak pada profil non-simulasi"}
    opts = {"kategori_andaian": kategori_andaian, "catatan": catatan,
            "simulasi": simulasi, "user_id": user_id, "ip": ip}
    if urls:
        # Pending caller writes must join this transaction, not commit early.
        db.flush()
        # SQLite legacy mode opens no transaction for SELECT/SAVEPOINT, so a
        # bare savepoint release would persist despite a later rollback.
        if not db.connection().connection.driver_connection.in_transaction:
            db.execute(text("BEGIN IMMEDIATE"))
    for start in range(0, len(urls), IMPORT_BATCH):
        chunk = urls[start:start + IMPORT_BATCH]
        try:
            with db.begin_nested():
                chunk_out = _import_chunk_bulk(db, chunk, source, opts)
        except IntegrityError:
            # Concurrent writer won a unique key; retry this chunk with
            # per-URL savepoints so collisions stay isolated.
            chunk_out = _import_chunk_sequential(db, chunk, source, opts)
        hasil.extend(chunk_out[0])
        for key, value in chunk_out[1].items():
            ringkasan[key] += value
    if commit:
        db.commit()
    return {"hasil": hasil, "ringkasan": ringkasan}


IMPORT_BATCH = 500


def _import_chunk_bulk(db: Session, urls: list[str], source,
                       opts: dict) -> tuple[list[dict], dict]:
    """Bounded read/write pass: one dedupe query and batched inserts per chunk."""
    entries: list[dict | None] = []
    for raw in urls:
        if not isinstance(raw, str):
            entries.append({"result": {"url": str(raw)[:300], "status": "invalid",
                                       "error": "URL harus berupa teks"}})
            continue
        raw = raw.strip()
        if not raw:
            entries.append(None)
            continue
        err = validate_competition_url(raw)
        if err:
            entries.append({"result": {"url": raw, "status": "invalid", "error": err}})
            continue
        norm = normalize_url(raw)
        parsed = urlsplit(norm)
        entries.append({"url": raw, "key": dedupe_key(raw), "norm": norm,
                        "host": parsed.hostname, "path": parsed.path or "",
                        "result": None})

    valid = [entry for entry in entries if entry and entry.get("url")]
    keys = [entry["key"] for entry in valid]
    existing: dict[str, int] = {}
    if keys:
        existing = dict(db.execute(
            select(Candidate.dedupe_key, Candidate.id)
            .where(Candidate.dedupe_key.in_(keys))).all())
    hosts = {entry["host"] for entry in valid if entry["host"]}
    known_hosts = set()
    if hosts:
        known_hosts = set(db.scalars(
            select(Domain.host).where(Domain.host.in_(hosts))).all())

    used = 0
    if source is not None:
        if source.tanggal_reset < utcnow():
            source.used_today = 0
            source.tanggal_reset = utcnow()
        used = source.used_today
    planned: dict[str, dict] = {}
    fresh: list[dict] = []
    for entry in valid:
        key = entry["key"]
        if key in existing:
            entry["result"] = {"url": entry["url"], "status": "duplikat",
                               "candidate_id": existing[key]}
        elif key in planned:
            entry["result"] = {"url": entry["url"], "status": "duplikat",
                               "candidate_id": None, "_first": planned[key]}
        elif source is not None and (not source.enabled or used >= source.kuota_harian):
            entry["result"] = {"url": entry["url"], "status": "kuota_tercapai",
                               "error": f"kuota harian sumber '{source.slug}' tercapai"}
        else:
            entry["candidate"] = Candidate(
                url_asli=entry["url"], url_normatif=entry["norm"], host=entry["host"],
                path=entry["path"], dedupe_key=key, source_id=source.id if source else None,
                kategori_andaian=opts["kategori_andaian"], simulasi=opts["simulasi"],
                status="kandidat_baru", catatan=opts["catatan"])
            entry["result"] = {"url": entry["url"], "status": "dibuat", "candidate_id": None}
            planned[key] = entry
            fresh.append(entry)
            used += 1

    for host in sorted({entry["host"] for entry in fresh} - known_hosts):
        db.add(Domain(host=host))
    if fresh:
        db.add_all([entry["candidate"] for entry in fresh])
        db.flush()
        records, audits, observations = [], [], []
        for entry in fresh:
            cand = entry["candidate"]
            entry["result"]["candidate_id"] = cand.id
            records.append(TilikRecord(candidate_id=cand.id, simulasi=bool(cand.simulasi),
                                       dedupe_key=cand.dedupe_key,
                                       status_investigasi=_cand_to_internal(cand.status)))
            audits.append(AuditLog(
                user_id=opts["user_id"], modul="jelajah", aksi="kandidat_dibuat",
                subjek=entry["url"][:256],
                detail=json.dumps({"candidate_id": cand.id, "dedupe_key": cand.dedupe_key,
                                   "sumber": source.slug if source else None},
                                  ensure_ascii=False, default=str), ip=opts["ip"]))
            if opts["user_id"] is not None:
                observations.append(TilikObservation(
                    candidate_id=cand.id, user_id=opts["user_id"],
                    url_asli=entry["url"][:512], sumber="jelajah"[:64]))
        db.add_all(records + audits + observations)
        db.flush()
        if source is not None:
            source.used_today = used

    ringkasan = {"dibuat": len(fresh), "duplikat": 0, "invalid": 0,
                 "kuota_tercapai": 0}
    for entry in entries:
        if entry is None:
            continue
        if entry.get("url") and entry["result"].get("_first") is not None:
            entry["result"]["candidate_id"] = entry["result"].pop("_first")["candidate"].id
        status = entry["result"]["status"]
        if status in ringkasan and status != "dibuat":
            ringkasan[status] += 1
        elif status == "invalid":
            ringkasan["invalid"] += 1
    return [entry["result"] for entry in entries if entry is not None], ringkasan


def _import_chunk_sequential(db: Session, urls: list[str], source,
                             opts: dict) -> tuple[list[dict], dict]:
    """Original per-URL savepoint path for a concurrent uniqueness conflict."""
    from .tilik import ensure_record
    hasil: list[dict] = []
    ringkasan = {"dibuat": 0, "duplikat": 0, "invalid": 0, "kuota_tercapai": 0}
    for raw in urls:
        if not isinstance(raw, str):
            hasil.append({"url": str(raw)[:300], "status": "invalid",
                          "error": "URL harus berupa teks"})
            ringkasan["invalid"] += 1
            continue
        raw = raw.strip()
        if not raw:
            continue
        err = validate_competition_url(raw)
        if err:
            hasil.append({"url": raw, "status": "invalid", "error": err})
            ringkasan["invalid"] += 1
            continue
        key = dedupe_key(raw)
        existing = db.scalar(select(Candidate).where(Candidate.dedupe_key == key))
        if existing:
            hasil.append({"url": raw, "status": "duplikat", "candidate_id": existing.id})
            ringkasan["duplikat"] += 1
            continue
        if source is not None and not source.can_use(1):
            hasil.append({"url": raw, "status": "kuota_tercapai",
                          "error": f"kuota harian sumber '{source.slug}' tercapai"})
            ringkasan["kuota_tercapai"] += 1
            continue
        norm = normalize_url(raw)
        parsed = urlsplit(norm)
        cand = Candidate(url_asli=raw, url_normatif=norm, host=parsed.hostname,
                         path=parsed.path or "", dedupe_key=key,
                         source_id=source.id if source else None,
                         kategori_andaian=opts["kategori_andaian"],
                         simulasi=opts["simulasi"], status="kandidat_baru",
                         catatan=opts["catatan"])
        try:
            with db.begin_nested():
                if not db.scalar(select(Domain).where(Domain.host == parsed.hostname)):
                    db.add(Domain(host=parsed.hostname))
                db.add(cand)
                db.flush()
        except IntegrityError:
            hasil.append({"url": raw, "status": "duplikat", "candidate_id": None,
                          "error": "kunci deduplikasi bentrok (race)"})
            ringkasan["duplikat"] += 1
            continue
        from .tilik import ensure_record
        ensure_record(db, cand, user_id=opts["user_id"], sumber="jelajah")
        if source is not None:
            source.consume(1)
        audit_fn(db, "jelajah", "kandidat_dibuat", subjek=raw,
                 detail={"candidate_id": cand.id, "dedupe_key": key,
                         "sumber": source.slug if source else None},
                 user_id=opts["user_id"], ip=opts["ip"])
        hasil.append({"url": raw, "status": "dibuat", "candidate_id": cand.id})
        ringkasan["dibuat"] += 1
    return hasil, ringkasan
