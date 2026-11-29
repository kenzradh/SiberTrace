"""Adapter terpisah untuk informasi resmi kompetisi.

Tidak ada endpoint internal panitia, database peserta, atau akun orang lain.
Bila mekanisme resmi tidak tersedia, status tetap `belum_diketahui`. Submit
manual tidak pernah dipakai sebagai probing.
"""
from __future__ import annotations

import csv
import io
import json
from urllib.parse import quote

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import mode_lock, tilik
from .models import (Candidate, SystemSetting, TilikOfficialCheck, TilikRecord,
                     utcnow)
from .rekam import audit as audit_fn
from .urls import dedupe_key, normalize_url, validate_competition_url

MAX_ROWS = 2000
VALID_RESMI = {"belum_diketahui", "menunggu", "valid", "ditolak", "duplikat"}
VALID_DUPLIKAT = {"belum_diketahui", "tidak_duplikat", "duplikat"}
VALID_BLOCK = {"belum_diketahui", "diblokir", "tidak_diblokir"}


class OfficialError(ValueError):
    pass


def latest_block_statuses(db: Session,
                          candidate_id: int | None = None) -> dict[int, str]:
    """Resolve latest explicit block status, ignoring unknown observations."""
    stmt = select(TilikOfficialCheck).where(
        TilikOfficialCheck.status_pemblokiran_resmi.in_(
            ("diblokir", "tidak_diblokir"))).order_by(TilikOfficialCheck.id)
    if candidate_id is not None:
        rec_ids = select(TilikRecord.id).where(TilikRecord.candidate_id == candidate_id)
        stmt = stmt.where(or_(TilikOfficialCheck.candidate_id == candidate_id,
                              TilikOfficialCheck.tilik_id.in_(rec_ids)))
    out: dict[int, str] = {}
    for check in db.scalars(stmt).all():
        cid = check.candidate_id
        if cid is None and check.tilik_id is not None:
            record = db.get(TilikRecord, check.tilik_id)
            cid = record.candidate_id if record is not None else None
        if cid is not None:
            out[cid] = check.status_pemblokiran_resmi
    return out


def resolve_block_status(db: Session, candidate_id: int | None) -> str:
    if candidate_id is None:
        return "belum_diketahui"
    return latest_block_statuses(db, candidate_id).get(candidate_id, "belum_diketahui")


def _setting(db: Session, key: str, default: dict) -> dict:
    row = db.get(SystemSetting, key)
    if row is None:
        return default
    try:
        value = json.loads(row.value)
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, dict) else default


def availability(db: Session, settings) -> dict:
    cfg = _setting(db, "tilik.official_api", {})
    izin = _setting(db, "izin.tilik_api", {})
    reasons = []
    if not cfg.get("enabled"):
        reasons.append("API resmi belum diaktifkan admin")
    if not str(cfg.get("url", "")).strip():
        reasons.append("URL API resmi belum dikonfigurasi")
    if izin.get("allowed") is not True or not izin.get("allowed_by"):
        reasons.append("izin.tilik_api belum diberikan")
    if not mode_lock.network_allowed(db, settings.profile):
        reasons.append("profil/mode jaringan tidak mengizinkan akses API")
    return {"manual": True, "csv": True, "json": True,
            "api": not reasons, "api_alasan": None if not reasons else "; ".join(reasons),
            "catatan": "Tanpa API resmi, status global tetap BELUM DIKETAHUI."}


def _row(raw: dict, sumber: str, jenis: str) -> dict:
    if not isinstance(raw, dict):
        raise OfficialError("setiap baris harus objek")
    url = raw.get("url") or raw.get("url_normatif") or raw.get("dedupe_key")
    if not isinstance(url, str) or not url.strip():
        raise OfficialError("kolom url wajib diisi")
    url = url.strip()
    if validate_competition_url(url) is not None:
        raise OfficialError(f"url tidak sah: {url[:120]}")
    status_mentah = raw.get("status_resmi") or raw.get("status_verifikasi_resmi")
    if not isinstance(status_mentah, str) or not status_mentah.strip():
        raise OfficialError("status_resmi wajib diisi eksplisit")
    resmi = status_mentah.strip()
    dup = str(raw.get("status_duplikasi") or raw.get("status_duplikasi_global")
              or "belum_diketahui").strip()
    block = str(raw.get("status_pemblokiran_resmi") or "belum_diketahui").strip()
    if resmi not in VALID_RESMI:
        raise OfficialError(f"status_resmi tidak dikenal: {resmi}")
    if dup not in VALID_DUPLIKAT:
        raise OfficialError(f"status_duplikasi tidak dikenal: {dup}")
    if block not in VALID_BLOCK:
        raise OfficialError(f"status_pemblokiran_resmi tidak dikenal: {block}")
    if resmi == "duplikat":
        dup = "duplikat"
    if resmi == "valid" and dup == "duplikat":
        raise OfficialError("status valid tidak boleh sekaligus duplikat")
    return {
        "url": url, "status_resmi": resmi, "status_duplikasi": dup,
        "status_pemblokiran_resmi": block,
        "alasan": str(raw.get("alasan") or raw.get("reason") or "")[:2000],
        "sumber": str(raw.get("sumber") or sumber)[:256],
        "sumber_jenis": jenis,
        "external_ref": str(raw.get("external_ref") or "")[:128],
        "data_mentah": raw,
    }


def parse_import(payload: dict) -> list[dict]:
    fmt = str(payload.get("format") or "json").lower()
    content = payload.get("content")
    sumber = str(payload.get("sumber") or "impor resmi")[:256]
    if fmt not in ("csv", "json", "manual"):
        raise OfficialError("format harus csv, json, atau manual")
    rows: list[dict] = []
    if fmt == "manual":
        rows = [_row(payload, sumber, "manual")]
    elif fmt == "json":
        if not isinstance(content, str):
            raise OfficialError("content JSON harus teks")
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise OfficialError("JSON tidak valid") from exc
        items = data.get("results") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise OfficialError("JSON harus daftar hasil atau objek results")
        rows = [_row(item, sumber, "json") for item in items]
    else:
        if not isinstance(content, str):
            raise OfficialError("content CSV harus teks")
        try:
            reader = csv.DictReader(io.StringIO(content), strict=True)
            required = {"url"}
            if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
                raise OfficialError("CSV wajib memiliki header url")
            known = {"url", "status_resmi", "status_verifikasi_resmi",
                     "status_duplikasi", "status_duplikasi_global",
                     "status_pemblokiran_resmi", "alasan",
                     "reason", "sumber", "external_ref"}
            if not set(reader.fieldnames).issubset(known):
                raise OfficialError("CSV memiliki kolom tidak dikenal")
            rows = [_row(item, sumber, "csv") for item in reader]
        except csv.Error as exc:
            raise OfficialError("CSV tidak valid") from exc
    if not rows:
        raise OfficialError("tidak ada baris hasil")
    if len(rows) > MAX_ROWS:
        raise OfficialError(f"maksimal {MAX_ROWS} baris")
    return rows


def _candidate(db: Session, url: str) -> Candidate | None:
    """Cocokkan exact dulu, lalu normalisasi, terakhir kunci kompetisi."""
    cand = db.scalar(select(Candidate).where(Candidate.url_asli == url).limit(1))
    if cand is not None:
        return cand
    norm = normalize_url(url)
    if norm:
        cand = db.scalar(select(Candidate).where(
            Candidate.url_normatif == norm).limit(1))
        if cand is not None:
            return cand
    key = dedupe_key(url)
    if key:
        return db.scalar(select(Candidate).where(
            Candidate.dedupe_key == key).limit(1))
    return None


def import_rows(db: Session, settings, rows: list[dict], user_id: int | None) -> dict:
    prepared = []
    unmatched = []
    duplicates = []
    seen: dict[tuple[str, str], tuple[int, str, str]] = {}
    for row in rows:
        cand = _candidate(db, row["url"])
        if cand is None:
            unmatched.append(row["url"])
            continue
        if cand.simulasi and settings.profile != "simulasi":
            raise OfficialError("hasil resmi untuk data simulasi ditolak pada profil non-simulasi")
        if row["external_ref"]:
            ref_key = (row["sumber"], row["external_ref"])
            current = (cand.id, row["status_resmi"], row["status_duplikasi"],
                       row["status_pemblokiran_resmi"])
            prior = seen.get(ref_key)
            if prior is not None:
                if prior != current:
                    raise OfficialError(
                        "external_ref ganda dalam satu impor untuk hasil berbeda")
                duplicates.append(row["external_ref"])
                continue
            seen[ref_key] = current
            existing = db.scalar(select(TilikOfficialCheck).where(
                TilikOfficialCheck.external_ref == row["external_ref"],
                TilikOfficialCheck.sumber == row["sumber"]))
            if existing is not None:
                if (existing.candidate_id != cand.id
                        or existing.status_verifikasi_resmi != row["status_resmi"]
                        or existing.status_duplikasi_global != row["status_duplikasi"]
                        or existing.status_pemblokiran_resmi
                        != row["status_pemblokiran_resmi"]):
                    raise OfficialError(
                        "external_ref sudah dipakai untuk hasil berbeda")
                duplicates.append(row["external_ref"])
                continue
        prepared.append((cand, row))
    if not prepared:
        return {"diimpor": 0, "tidak_ditemukan": unmatched, "idempoten": duplicates,
                "hasil": []}
    hasil = []
    now = utcnow()
    for cand, row in prepared:
        rec = tilik.ensure_record(db, cand, user_id=user_id, sumber="impor_resmi")
        check = TilikOfficialCheck(
            tilik_id=rec.id, candidate_id=cand.id, url=row["url"],
            status_duplikasi_global=row["status_duplikasi"],
            status_verifikasi_resmi=row["status_resmi"],
            status_pemblokiran_resmi=row["status_pemblokiran_resmi"],
            alasan=row["alasan"],
            sumber=row["sumber"], sumber_jenis=row["sumber_jenis"],
            external_ref=row["external_ref"],
            data_mentah=json.dumps(row["data_mentah"], ensure_ascii=False)[:4000],
            diperiksa_at=now, diimpor_oleh=user_id,
        )
        db.flush()
        try:
            with db.begin_nested():
                db.add(check)
                db.flush()
        except IntegrityError as exc:
            existing = db.scalar(select(TilikOfficialCheck).where(
                TilikOfficialCheck.external_ref == row["external_ref"],
                TilikOfficialCheck.sumber == row["sumber"]))
            if existing is not None and existing.external_ref:
                if (existing.candidate_id != cand.id
                        or existing.status_verifikasi_resmi != row["status_resmi"]
                        or existing.status_duplikasi_global != row["status_duplikasi"]
                        or existing.status_pemblokiran_resmi
                        != row["status_pemblokiran_resmi"]):
                    raise OfficialError(
                        "external_ref bentrok untuk hasil berbeda") from exc
                duplicates.append(row["external_ref"])
                continue
            raise OfficialError("external_ref bentrok saat impor") from exc
        # "belum_diketahui" tidak boleh menurunkan status yang sudah resmi.
        if row["status_resmi"] != "belum_diketahui":
            rec.status_verifikasi_resmi = row["status_resmi"]
        if row["status_duplikasi"] != "belum_diketahui":
            rec.status_duplikasi_global = row["status_duplikasi"]
        if row["status_pemblokiran_resmi"] != "belum_diketahui":
            rec.status_pemblokiran_resmi = row["status_pemblokiran_resmi"]
        rec.last_official_check_at = now
        rec.official_source = row["sumber"]
        rec.official_checked_by = user_id
        tilik.refresh_priority(db, rec, cand)
        audit_fn(db, "tilik", "impor_resmi", subjek=f"cand#{cand.id}",
                  detail={"status": row["status_resmi"], "duplikasi": row["status_duplikasi"],
                          "pemblokiran": row["status_pemblokiran_resmi"],
                          "sumber": row["sumber"], "jenis": row["sumber_jenis"]},
                 user_id=user_id)
        hasil.append({"candidate_id": cand.id, "status_verifikasi_resmi": row["status_resmi"],
                      "status_duplikasi_global": row["status_duplikasi"],
                      "status_pemblokiran_resmi": row["status_pemblokiran_resmi"]})
    cadangan = db.scalar(select(TilikRecord).where(
        TilikRecord.status_investigasi == "kandidat_cadangan",
        TilikRecord.status_review == "disetujui",
        TilikRecord.status_pengiriman == "belum_dikirim",
        TilikRecord.status_duplikasi_internal.notin_(tilik.DUPLICATE_INTERNAL),
        TilikRecord.status_duplikasi_global != "duplikat",
        TilikRecord.status_verifikasi_resmi.notin_(("valid", "ditolak", "duplikat")),
    ).order_by(TilikRecord.priority_score.desc(), TilikRecord.id))
    return {"diimpor": len(hasil), "tidak_ditemukan": unmatched,
            "idempoten": duplicates, "hasil": hasil,
            "cadangan_berikutnya": cadangan.candidate_id if cadangan else None,
            "catatan": "Tidak ada kandidat pengganti yang dikirim otomatis."}


def check_api(db: Session, settings, rec: TilikRecord,
              user_id: int | None = None) -> dict:
    """Panggil API resmi HANYA bila admin mengaktifkan, mengizinkan, dan URL jelas."""
    status = availability(db, settings)
    if not status["api"]:
        raise tilik.TilikNotAvailable(status["api_alasan"])
    cand = db.get(Candidate, rec.candidate_id)
    if cand is None:
        raise OfficialError("kandidat tidak ditemukan")
    if cand.simulasi and settings.profile != "simulasi":
        raise OfficialError("data simulasi tidak boleh diperiksa resmi pada profil non-simulasi")
    cfg = _setting(db, "tilik.official_api", {})
    url = str(cfg.get("url", "")).strip()
    if "{url}" in url:
        url = url.replace("{url}", quote(cand.url_normatif, safe=""))
    else:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}url={quote(cand.url_normatif, safe='')}"
    from .ssrf import NetworkBlocked, fetch_isolated
    try:
        res = fetch_isolated(url, max_bytes=256 * 1024,
                             timeout_s=float(cfg.get("timeout_s", 10)),
                             max_redirects=1,
                             max_total_seconds=float(cfg.get("timeout_s", 10)) + 5)
    except NetworkBlocked as exc:
        raise tilik.TilikNotAvailable(f"pemeriksaan resmi gagal: {exc}") from exc
    if res.status != 200:
        raise tilik.TilikNotAvailable(f"API resmi menjawab HTTP {res.status}")
    try:
        data = json.loads(res.content.decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise tilik.TilikNotAvailable("respons API resmi bukan JSON") from exc
    item = data.get("result") if isinstance(data, dict) else data
    if not isinstance(item, dict):
        raise tilik.TilikNotAvailable("skema respons API resmi tidak dikenal")
    item = dict(item)
    # URL, sumber, dan format tidak boleh ditentukan oleh respons pihak ketiga.
    item["url"] = cand.url_normatif
    item["sumber"] = str(cfg.get("sumber") or "api resmi")
    rows = parse_import({**item, "format": "manual"})
    for row in rows:
        row["sumber_jenis"] = "api"
    result = import_rows(db, settings, rows, user_id=user_id)
    return {**result, "sumber": item["sumber"], "diperiksa_at": utcnow().isoformat()}
