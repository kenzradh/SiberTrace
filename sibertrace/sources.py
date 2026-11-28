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

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Candidate, Domain, Source
from .rekam import audit as audit_fn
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
        url_norm = normalize_url(raw)
        host = urlsplit(url_norm).hostname
        p = urlsplit(url_norm)
        cand = Candidate(
            url_asli=raw, url_normatif=url_norm, host=host, path=p.path or "",
            dedupe_key=key, source_id=source.id if source else None,
            kategori_andaian=kategori_andaian, simulasi=simulasi,
            status="kandidat_baru", catatan=catatan,
        )
        try:
            with db.begin_nested():
                # Query before adding Candidate: autoflush must stay inside
                # this URL's savepoint, never escape the conflict handler.
                if not db.scalar(select(Domain).where(Domain.host == host)):
                    db.add(Domain(host=host))
                db.add(cand)
                db.flush()
        except IntegrityError:
            hasil.append({"url": raw, "status": "duplikat", "candidate_id": None,
                          "error": "kunci deduplikasi bentrok (race)"})
            ringkasan["duplikat"] += 1
            continue
        from .tilik import ensure_record
        ensure_record(db, cand, user_id=user_id, sumber="jelajah")
        if source is not None:
            source.consume(1)
        audit_fn(db, "jelajah", "kandidat_dibuat", subjek=raw,
                 detail={"candidate_id": cand.id, "dedupe_key": key,
                         "sumber": source.slug if source else None},
                 user_id=user_id, ip=ip)
        hasil.append({"url": raw, "status": "dibuat", "candidate_id": cand.id})
        ringkasan["dibuat"] += 1
    if commit:
        db.commit()
    return {"hasil": hasil, "ringkasan": ringkasan}
