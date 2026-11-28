"""Tilik: deduplikasi berlapis, prioritas, antrean, dan klaim pengiriman.

Batas penting:
- Deduplikasi internal/global hanya *indikasi* sampai panitia menyatakan hasil.
- Tidak ada submit otomatis dan tidak ada akses ke akun/server peserta lain.
- Klaim di sini hanya mengunci operator di instalasi ini; tidak mengunci
  peserta lain pada server panitia.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import timedelta

from sqlalchemy import and_, case, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import integritas
from .models import (Candidate, Evidence, Investigation, Report, ReportItem, Review,
                     RiskScore, ScanResult, SystemSetting, TilikObservation,
                     TilikOfficialCheck, TilikRecord, TilikSubmissionEvent, utcnow)
from .rekam import audit as audit_fn
from .urls import dedupe_key, normalize_url

CLAIM_TTL = timedelta(minutes=15)
PRIORITY_VERSION = "v1"
TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)

DEFAULT_WEIGHTS = {
    "risk": 0.30, "evidence": 0.20, "freshness": 0.10,
    "relationship": 0.10, "review": 0.15, "official": 0.10,
    "duplicate_risk": 0.05,
}

SEND_RESULTS = {"terkirim": "dikirim_manual", "gagal": "pengiriman_gagal",
                "tidak_pasti": "pengiriman_tidak_pasti", "menunggu": "menunggu_hasil"}
CLAIMABLE_SEND = {"belum_dikirim", "pengiriman_gagal", "pengiriman_tidak_pasti",
                  "menunggu_hasil"}
DUPLICATE_INTERNAL = ("duplikat_internal", "duplikat_aturan_kompetisi")
SENDABLE_CANDIDATE = ("disetujui_dilaporkan",)


class TilikError(RuntimeError):
    pass


class TilikConflict(TilikError):
    pass


class TilikNotAvailable(TilikError):
    pass


class TilikIntegrityError(TilikError):
    def __init__(self, alasan: list[str]):
        self.alasan = alasan
        super().__init__("; ".join(alasan))


def _json_load(raw: str | None, default):
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _setting_json(db: Session, key: str, default: dict) -> dict:
    row = db.get(SystemSetting, key)
    return _json_load(row.value if row else None, default) or default


def _latest_text(db: Session, cand: Candidate) -> str:
    scan = db.scalar(select(ScanResult).where(
        ScanResult.candidate_id == cand.id, ScanResult.stage == "sisir"
    ).order_by(ScanResult.id.desc()))
    data = _json_load(scan.data if scan else "{}", {})
    return " ".join(str(data.get(k, "")) for k in ("judul", "deskripsi", "teks"))[:6000]


def content_fingerprint(text: str) -> str:
    """SimHash 64-bit untuk kemiripan konten; bukan kunci deduplikasi resmi."""
    tokens = set(TOKEN_RE.findall((text or "").lower()))
    if not tokens:
        return ""
    vector = [0] * 64
    for token in tokens:
        h = int(hashlib.sha256(token.encode()).hexdigest()[:16], 16)
        for i in range(64):
            vector[i] += 1 if (h >> i) & 1 else -1
    bits = 0
    for i, value in enumerate(vector):
        if value >= 0:
            bits |= 1 << i
    return f"{bits:016x}"


def fingerprint_distance(a: str, b: str) -> int:
    try:
        return (int(a, 16) ^ int(b, 16)).bit_count()
    except (TypeError, ValueError):
        return 64


def _cand_to_internal(status: str) -> str:
    return {
        "kandidat_baru": "kandidat_baru", "menunggu_pemeriksaan": "menunggu_investigasi",
        "sedang_dianalisis": "sedang_diperiksa", "butuh_bukti_tambahan": "butuh_bukti_tambahan",
        "menunggu_validasi_manusia": "menunggu_validasi_manusia",
        "disetujui_dilaporkan": "disetujui", "tidak_cukup_bukti": "butuh_bukti_tambahan",
        "ditolak": "ditolak", "duplikat": "ditolak", "sudah_dilaporkan": "disetujui",
    }.get(status, "kandidat_baru")


def sync_from_candidate(rec: TilikRecord, cand: Candidate) -> None:
    """Sinkronkan status keputusan Sidik tanpa menimpa antrean manual Tilik."""
    manual = {"siap_dikirim", "kandidat_cadangan"}
    target = _cand_to_internal(cand.status)
    if cand.status in ("disetujui_dilaporkan", "sudah_dilaporkan"):
        if rec.status_investigasi not in manual:
            rec.status_investigasi = target
        rec.status_review = "disetujui"
    elif cand.status in ("ditolak", "duplikat"):
        # Penolakan Sidik membatalkan antrean manual apa pun.
        rec.status_investigasi = target
        rec.status_review = "ditolak"
        if cand.status == "duplikat":
            rec.status_duplikasi_internal = "duplikat_aturan_kompetisi"
    elif cand.status == "menunggu_validasi_manusia":
        if rec.status_investigasi not in manual:
            rec.status_investigasi = target
        rec.status_review = "menunggu"
    elif rec.status_investigasi in ("kandidat_baru", "menunggu_investigasi",
                                     "sedang_diperiksa", "butuh_bukti_tambahan"):
        rec.status_investigasi = target


def ensure_record(db: Session, cand: Candidate, user_id: int | None = None,
                  sumber: str = "") -> TilikRecord:
    rec = db.scalar(select(TilikRecord).where(TilikRecord.candidate_id == cand.id))
    if rec is None:
        rec = TilikRecord(candidate_id=cand.id, simulasi=bool(cand.simulasi),
                          dedupe_key=cand.dedupe_key,
                          status_investigasi=_cand_to_internal(cand.status))
        text = _latest_text(db, cand)
        if text:
            rec.content_fingerprint = content_fingerprint(text)
        try:
            with db.begin_nested():
                db.add(rec)
                db.flush()
        except IntegrityError:
            # Dua GET/worker dapat membuat rekaman bersamaan; pakai pemenang.
            rec = db.scalar(select(TilikRecord).where(
                TilikRecord.candidate_id == cand.id))
            if rec is None:
                raise
    sync_from_candidate(rec, cand)
    if user_id is not None:
        record_observation(db, cand, user_id, sumber=sumber)
    return rec


def record_observation(db: Session, cand: Candidate, user_id: int | None,
                       url_asli: str = "", sumber: str = "") -> TilikObservation | None:
    if user_id is None:
        return None
    row = db.scalar(select(TilikObservation).where(
        TilikObservation.candidate_id == cand.id, TilikObservation.user_id == user_id))
    if row is not None:
        return row
    row = TilikObservation(candidate_id=cand.id, user_id=user_id,
                           url_asli=(url_asli or cand.url_asli)[:512], sumber=sumber[:64])
    db.add(row)
    return row


def rintis_sync(db: Session, user_id: int | None = None) -> int:
    """Rintis: daftarkan kandidat lama yang belum punya rekaman Tilik."""
    missing = db.scalars(select(Candidate).where(
        ~exists().where(TilikRecord.candidate_id == Candidate.id))).all()
    for cand in missing:
        ensure_record(db, cand, user_id=user_id, sumber="rintis")
    return len(missing)


def _add_id(rows: list[dict], candidate_id: int, url: str, host: str,
            alasan: str) -> None:
    if all(row["candidate_id"] != candidate_id for row in rows):
        rows.append({"candidate_id": candidate_id, "url": url,
                     "host": host, "alasan": alasan})


def check_duplicates(db: Session, cand: Candidate, user_id: int | None = None) -> dict:
    """Periksa seluruh lapisan duplikasi internal yang tersedia secara lokal."""
    rintis_sync(db)
    rec = ensure_record(db, cand)
    exact: list[dict] = []
    normalized: list[dict] = []
    competition: list[dict] = []
    content: list[dict] = []
    cross_member: list[dict] = []

    self_norm = normalize_url(cand.url_asli)
    self_key = dedupe_key(cand.url_asli)
    others = db.scalars(select(Candidate).where(
        Candidate.id != cand.id,
        or_(Candidate.url_asli == cand.url_asli,
            Candidate.url_normatif == self_norm,
            Candidate.dedupe_key == self_key))).all()
    for other in others:
        if other.url_asli == cand.url_asli:
            _add_id(exact, other.id, other.url_normatif, other.host,
                    "URL persis sama")
        if self_norm and other.url_normatif == self_norm:
            _add_id(normalized, other.id, other.url_normatif, other.host,
                    "URL setelah normalisasi sama")
        if self_key and other.dedupe_key == self_key:
            _add_id(competition, other.id, other.url_normatif, other.host,
                    "kunci deduplikasi aturan kompetisi sama")

    self_text = _latest_text(db, cand)
    self_fp = rec.content_fingerprint or content_fingerprint(self_text)
    if self_fp:
        rec.content_fingerprint = self_fp
    try:
        self_bits = int(self_fp, 16) if self_fp else None
    except (TypeError, ValueError):
        # Sidik lama/rusak tidak boleh membuat pemeriksaan duplikasi 500.
        self_bits = None
        rec.content_fingerprint = ""
        self_fp = ""
    title_matches: list[dict] = []
    # Proyeksi kolom: hindari memuat dua entitas ORM untuk setiap rekaman.
    for rec_id, cid, other_fp, title_hash, url, host in db.execute(
            select(TilikRecord.id, TilikRecord.candidate_id,
                   TilikRecord.content_fingerprint, Candidate.title_hash,
                   Candidate.url_normatif, Candidate.host)
            .join(Candidate, Candidate.id == TilikRecord.candidate_id)
            .where(TilikRecord.id != rec.id).order_by(TilikRecord.id)).all():
        if not other_fp:
            other = db.get(Candidate, cid)
            other_text = _latest_text(db, other) if other is not None else ""
            if other_text:
                other_fp = content_fingerprint(other_text)
                other_rec = db.get(TilikRecord, rec_id)
                if other_rec is not None:
                    other_rec.content_fingerprint = other_fp
        if self_bits is not None and other_fp:
            try:
                distance = (int(other_fp, 16) ^ self_bits).bit_count()
            except (TypeError, ValueError):
                distance = 64
            if distance <= 10:
                _add_id(content, cid, url, host,
                        "kemiripan konten (SimHash)")
                continue
        if cand.title_hash and title_hash == cand.title_hash:
            _add_id(title_matches, cid, url, host,
                    "judul ternormalisasi sama")

    ids = {cand.id, *(row["candidate_id"] for row in exact + normalized + competition + content + title_matches)}
    reports: list[dict] = []
    for item, report in db.execute(
            select(ReportItem, Report).join(Report, Report.id == ReportItem.report_id)
            .where(ReportItem.candidate_id.in_(ids)).order_by(ReportItem.id.desc())).all():
        reports.append({"report_id": report.id, "candidate_id": item.candidate_id,
                        "status": report.status, "status_resmi": report.status_resmi,
                        "url": item.url})
    submissions = [{
        "id": e.id, "candidate_id": e.candidate_id, "aksi": e.aksi,
        "status": e.status,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    } for e in db.scalars(select(TilikSubmissionEvent).where(
        TilikSubmissionEvent.candidate_id.in_(ids)).order_by(
            TilikSubmissionEvent.id.desc()).limit(50)).all()]

    observations = db.scalars(select(TilikObservation).where(
        TilikObservation.candidate_id.in_(ids)).order_by(TilikObservation.id)).all()
    per_candidate: dict[int, list[int]] = {}
    for obs in observations:
        if obs.user_id is not None:
            per_candidate.setdefault(obs.candidate_id, []).append(obs.user_id)
    for cid, users in per_candidate.items():
        jumlah = len(set(users))
        if jumlah > 1:
            cross_member.append({"candidate_id": cid, "jumlah_anggota": jumlah,
                                 "alasan": "ditemukan lebih dari satu anggota"})

    if exact or normalized or competition:
        verdict = "duplikat_aturan_kompetisi"
    elif content:
        verdict = "kemiripan_konten"
    elif title_matches or cross_member or reports:
        verdict = "perlu_review"
    else:
        verdict = "unik"
    if title_matches and not content:
        content = title_matches

    risk = 0.0
    if exact:
        risk = max(risk, 0.95)
    if normalized:
        risk = max(risk, 0.90)
    if competition:
        risk = max(risk, 1.0)
    if content:
        risk = max(risk, 0.65)
    if title_matches:
        risk = max(risk, 0.50)
    if cross_member:
        risk = max(risk, 0.25)
    if reports:
        risk = max(risk, 0.70)
    risk = round(min(1.0, risk), 4)

    rec.status_duplikasi_internal = verdict
    rec.duplicate_risk_score = risk
    rec.last_internal_check_at = utcnow()
    if user_id is not None:
        rec.catatan = rec.catatan[:4000]
    refresh_priority(db, rec, cand)
    audit_fn(db, "tilik", "periksa_internal", subjek=f"cand#{cand.id}",
             detail={"verdict": verdict, "duplicate_risk": risk,
                     "exact": len(exact), "normalized": len(normalized),
                     "competition": len(competition), "content": len(content),
                     "cross_member": len(cross_member), "reports": len(reports)},
             user_id=user_id)
    return {
        "candidate_id": cand.id,
        "verdict": verdict,
        "status_duplikasi_internal": verdict,
        "duplicate_risk_score": risk,
        "indikasi": True,
        "catatan": "Indikasi internal, bukan keputusan panitia. URL berbeda belum tentu laporan sah.",
        "exact": exact, "normalized": normalized,
        "duplikasi_aturan_kompetisi": competition,
        "kemiripan_konten": content,
        "cross_member": cross_member,
        "historical_reports": reports,
        "submission_events": submissions,
        "checked_at": rec.last_internal_check_at.isoformat(),
    }


def _weights(db: Session) -> dict[str, float]:
    raw = _setting_json(db, "tilik.weights", DEFAULT_WEIGHTS)
    weights = dict(DEFAULT_WEIGHTS)
    for key, value in raw.items():
        if key in weights:
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(number) and number >= 0:
                weights[key] = number
    if sum(weights.values()) <= 0:
        return dict(DEFAULT_WEIGHTS)
    return weights


def evidence_quality(db: Session, cand: Candidate) -> float:
    evs = db.scalars(select(Evidence).where(Evidence.candidate_id == cand.id)).all()
    if not evs:
        return 0.0
    integrity = sum(1.0 if e.integrity_status == "valid" else
                    0.5 if e.integrity_status == "belum_diperiksa" else 0.0
                    for e in evs) / len(evs)
    complete = sum(1 for e in evs if e.lengkap) / len(evs)
    diversity = min(1.0, len({e.jenis for e in evs}) / 3.0)
    return round(0.55 * integrity + 0.30 * complete + 0.15 * diversity, 4)


def relationship_score(db: Session, cand: Candidate) -> float:
    """Hanya relasi berbasis bukti lintas host; variasi URL tidak diberi poin."""
    if not cand.title_hash:
        return 0.0
    hosts = {h for h in db.scalars(select(Candidate.host).where(
        Candidate.title_hash == cand.title_hash, Candidate.id != cand.id).distinct()).all()}
    if any(h != cand.host for h in hosts):
        return 1.0
    if hosts:
        return 0.1
    return 0.0


def _freshness(cand: Candidate) -> float:
    age_h = max(0.0, (utcnow() - cand.created_at).total_seconds() / 3600)
    return round(max(0.0, 1.0 - age_h / 168.0), 4)


def refresh_priority(db: Session, rec: TilikRecord, cand: Candidate | None = None) -> dict:
    cand = cand or db.get(Candidate, rec.candidate_id)
    risk = db.scalar(select(RiskScore).where(
        RiskScore.candidate_id == rec.candidate_id).order_by(RiskScore.id.desc()))
    components = {
        "risk": round((risk.total / 100.0) if risk else 0.0, 4),
        "evidence": evidence_quality(db, cand) if cand else 0.0,
        "freshness": _freshness(cand) if cand else 0.0,
        "relationship": relationship_score(db, cand) if cand else 0.0,
        "review": {"disetujui": 1.0, "menunggu": 0.5,
                   "ditolak": 0.0}.get(rec.status_review, 0.3),
        "official": {"valid": 1.0, "menunggu": 0.45,
                     "belum_diketahui": 0.6, "ditolak": 0.0,
                     "duplikat": 0.0}.get(rec.status_verifikasi_resmi, 0.6),
        "duplicate_risk": round(min(1.0, max(0.0, rec.duplicate_risk_score)), 4),
    }
    weights = _weights(db)
    denominator = sum(weights.values()) or 1.0
    positive = sum(weights[k] * components[k] for k in weights if k != "duplicate_risk")
    duplicate_penalty = weights["duplicate_risk"] * components["duplicate_risk"]
    score = round(max(0.0, min(100.0, 100.0 * (positive - duplicate_penalty) / denominator)), 2)
    rec.risk_score = components["risk"]
    rec.evidence_score = components["evidence"]
    rec.freshness_score = components["freshness"]
    rec.relationship_score = components["relationship"]
    rec.duplicate_risk_score = components["duplicate_risk"]
    rec.priority_score = score
    rec.priority_version = PRIORITY_VERSION
    rec.priority_components = json.dumps({
        "skor": components, "bobot": weights,
        "catatan": "Skor indikasi; probabilitas duplikasi bukan fakta. Poin resmi hanya dari panitia.",
    }, ensure_ascii=False)
    if cand is not None:
        cand.prioritas = round(score / 100.0, 4)
    return {"priority_score": score, "components": components, "weights": weights}


def _duplikat(rec: TilikRecord) -> bool:
    return (rec.status_duplikasi_internal in DUPLICATE_INTERNAL
            or rec.status_duplikasi_global == "duplikat"
            or rec.status_verifikasi_resmi == "duplikat")


def _sendable_candidate_ids():
    return select(Candidate.id).where(Candidate.status.in_(SENDABLE_CANDIDATE))


def _guard_profile(cand: Candidate, profile: str | None) -> None:
    if cand is not None and cand.simulasi and profile != "simulasi":
        raise TilikNotAvailable("data simulasi hanya boleh diproses pada profil simulasi")


def queue_for(rec: TilikRecord, cand: Candidate | None = None) -> str:
    if rec.status_duplikasi_global == "duplikat" or rec.status_verifikasi_resmi == "duplikat" \
            or rec.status_duplikasi_internal in ("duplikat_internal", "duplikat_aturan_kompetisi"):
        return "duplikat"
    if rec.status_verifikasi_resmi == "valid":
        return "valid"
    if rec.status_verifikasi_resmi == "ditolak" or rec.status_investigasi == "ditolak":
        return "ditolak"
    if rec.status_pengiriman in ("dikirim_manual", "menunggu_hasil", "sedang_dikirim_operator",
                                 "pengiriman_tidak_pasti"):
        return "menunggu_verifikasi"
    if (cand is not None and cand.status == "sudah_dilaporkan"
            and rec.status_pengiriman in ("belum_dikirim", "pengiriman_gagal")):
        return "menunggu_verifikasi"
    if rec.status_investigasi == "kandidat_cadangan":
        return "cadangan"
    if rec.status_investigasi in ("disetujui", "siap_dikirim") \
            and rec.status_pengiriman in ("belum_dikirim", "pengiriman_gagal") \
            and (cand is None or cand.status in SENDABLE_CANDIDATE):
        return "siap_kirim"
    if rec.status_investigasi == "menunggu_validasi_manusia" \
            or rec.status_duplikasi_internal in ("kemiripan_konten", "perlu_review"):
        return "review_manusia"
    return "investigasi"


def _official_latest(db: Session, rec: TilikRecord) -> TilikOfficialCheck | None:
    return db.scalar(select(TilikOfficialCheck).where(
        TilikOfficialCheck.tilik_id == rec.id).order_by(TilikOfficialCheck.id.desc()))


def serialize_record(db: Session, rec: TilikRecord) -> dict:
    cand = db.get(Candidate, rec.candidate_id)
    official = _official_latest(db, rec)
    events = db.scalars(select(TilikSubmissionEvent).where(
        TilikSubmissionEvent.tilik_id == rec.id).order_by(TilikSubmissionEvent.id.desc()).limit(20)).all()
    observations = db.scalars(select(TilikObservation).where(
        TilikObservation.candidate_id == rec.candidate_id)).all()
    return {
        "id": rec.id, "candidate_id": rec.candidate_id,
        "url": cand.url_normatif if cand else "", "url_asli": cand.url_asli if cand else "",
        "host": cand.host if cand else "", "path": cand.path if cand else "",
        "simulasi": rec.simulasi, "dedupe_key": rec.dedupe_key,
        "status_investigasi": rec.status_investigasi,
        "status_pengiriman": rec.status_pengiriman,
        "status_duplikasi_internal": rec.status_duplikasi_internal,
        "status_duplikasi_global": rec.status_duplikasi_global,
        "status_verifikasi_resmi": rec.status_verifikasi_resmi,
        "status_review": rec.status_review,
        "antrean": queue_for(rec, cand),
        "risk_score": rec.risk_score, "evidence_score": rec.evidence_score,
        "freshness_score": rec.freshness_score,
        "relationship_score": rec.relationship_score,
        "duplicate_risk_score": rec.duplicate_risk_score,
        "priority_score": rec.priority_score,
        "priority_components": _json_load(rec.priority_components, {}),
        "last_internal_check_at": rec.last_internal_check_at.isoformat() if rec.last_internal_check_at else None,
        "last_official_check_at": rec.last_official_check_at.isoformat() if rec.last_official_check_at else None,
        "official_source": rec.official_source,
        "official": None if not official else {
            "status_duplikasi_global": official.status_duplikasi_global,
            "status_verifikasi_resmi": official.status_verifikasi_resmi,
            "alasan": official.alasan, "sumber": official.sumber,
            "sumber_jenis": official.sumber_jenis,
            "diperiksa_at": official.diperiksa_at.isoformat() if official.diperiksa_at else None,
            "external_ref": official.external_ref,
        },
        "claimed_by": rec.claimed_by,
        "claimed_until": rec.claimed_until.isoformat() if rec.claimed_until else None,
        "observasi_anggota": len({o.user_id for o in observations if o.user_id is not None}),
        "riwayat_pengiriman": [{
            "aksi": e.aksi, "status": e.status,
            "catatan": e.catatan,
            "idempotency_key": (e.idempotency_key or "")[-8:],
            "created_at": e.created_at.isoformat() if e.created_at else None,
        } for e in events],
        "catatan": rec.catatan,
    }


def list_records(db: Session, antrean: str | None = None, status: str | None = None,
                 q: str | None = None, page: int = 1, per_page: int = 25) -> dict:
    rintis_sync(db)
    rows = db.execute(select(TilikRecord, Candidate).join(
        Candidate, Candidate.id == TilikRecord.candidate_id)).all()
    items = []
    for rec, cand in rows:
        sync_from_candidate(rec, cand)
        if antrean and queue_for(rec, cand) != antrean:
            continue
        if status and rec.status_investigasi != status:
            continue
        if q and q.lower() not in (cand.url_normatif or "").lower():
            continue
        items.append(serialize_record(db, rec))
    items.sort(key=lambda x: (x["priority_score"], x["candidate_id"]), reverse=True)
    total = len(items)
    page = max(1, page)
    per_page = max(1, min(100, per_page))
    return {"total": total, "page": page, "items": items[(page - 1) * per_page:page * per_page]}


def set_queue(db: Session, rec: TilikRecord, target: str, user_id: int,
              profile: str | None = None) -> dict:
    cand = db.get(Candidate, rec.candidate_id)
    _guard_profile(cand, profile)
    target = str(target or "")
    if target not in {"investigasi", "review_manusia", "siap_kirim", "cadangan"}:
        raise TilikError("antrean tujuan tidak dikenal")
    if target == "siap_kirim":
        if _duplikat(rec):
            raise TilikConflict("kandidat berstatus duplikat; tidak boleh siap kirim")
        if rec.status_verifikasi_resmi == "ditolak":
            raise TilikConflict("kandidat ditolak resmi; tidak boleh siap kirim")
        if cand is None or cand.status not in SENDABLE_CANDIDATE:
            raise TilikConflict("kandidat belum disetujui di Sidik")
        if rec.status_review != "disetujui" and rec.status_investigasi not in ("disetujui", "siap_dikirim"):
            raise TilikConflict("kandidat belum disetujui manusia")
        check = integritas.verify_candidate(db, cand, user_id=user_id,
                                            data_dir=None)
        if not check["layak"]:
            integritas.revoke_if_invalid(db, cand, user_id=user_id, data_dir=None)
            db.commit()  # bukti/penurunan status harus tetap tercatat
            raise TilikIntegrityError(check["alasan"])
        rec.status_investigasi = "siap_dikirim"
    elif target == "cadangan":
        rec.status_investigasi = "kandidat_cadangan"
    elif target == "review_manusia":
        rec.status_investigasi = "menunggu_validasi_manusia"
    else:
        rec.status_investigasi = "menunggu_investigasi"
    refresh_priority(db, rec, cand)
    audit_fn(db, "tilik", "masuk_antrean", subjek=f"cand#{cand.id}",
             detail={"antrean": target}, user_id=user_id)
    return serialize_record(db, rec)


def claim_submission(db: Session, rec: TilikRecord, user_id: int,
                     profile: str | None = None) -> TilikRecord:
    now = utcnow()
    cand = db.get(Candidate, rec.candidate_id)
    _guard_profile(cand, profile)
    if cand is not None:
        sync_from_candidate(rec, cand)
        db.flush()
    res = db.execute(update(TilikRecord).where(
        TilikRecord.id == rec.id,
        TilikRecord.status_investigasi == "siap_dikirim",
        TilikRecord.status_review == "disetujui",
        TilikRecord.candidate_id.in_(_sendable_candidate_ids()),
        TilikRecord.status_duplikasi_internal.notin_(DUPLICATE_INTERNAL),
        TilikRecord.status_duplikasi_global != "duplikat",
        TilikRecord.status_verifikasi_resmi.notin_(("duplikat", "ditolak")),
        or_(TilikRecord.status_pengiriman.in_(CLAIMABLE_SEND),
            and_(TilikRecord.status_pengiriman == "sedang_dikirim_operator",
                 or_(TilikRecord.claimed_until.is_(None), TilikRecord.claimed_until < now))),
        or_(TilikRecord.claimed_by.is_(None), TilikRecord.claimed_by == user_id,
            TilikRecord.claimed_until.is_(None), TilikRecord.claimed_until < now),
    ).values(claimed_by=user_id, claimed_until=now + CLAIM_TTL,
             status_pengiriman="sedang_dikirim_operator"))
    db.commit()
    if res.rowcount != 1:
        db.refresh(rec)
        raise TilikConflict("kandidat diklaim operator lain atau tidak siap dikirim")
    db.refresh(rec)
    audit_fn(db, "tilik", "klaim_pengiriman", subjek=f"cand#{rec.candidate_id}",
             detail={"claimed_until": rec.claimed_until.isoformat()}, user_id=user_id)
    db.commit()
    return rec


def release_submission(db: Session, rec: TilikRecord, user_id: int) -> None:
    res = db.execute(update(TilikRecord).where(
        TilikRecord.id == rec.id, TilikRecord.claimed_by == user_id).values(
            claimed_by=None, claimed_until=None,
            status_pengiriman="belum_dikirim"
            if rec.status_pengiriman == "sedang_dikirim_operator" else rec.status_pengiriman))
    db.commit()
    if res.rowcount != 1:
        raise TilikConflict("bukan pemilik klaim pengiriman")
    audit_fn(db, "tilik", "lepas_klaim_pengiriman", subjek=f"cand#{rec.candidate_id}",
             user_id=user_id)
    db.commit()


def record_submission(db: Session, rec: TilikRecord, user_id: int, key: str,
                      result: str, catatan: str = "", profile: str | None = None) -> dict:
    if result not in SEND_RESULTS:
        raise TilikError("hasil pengiriman tidak dikenal")
    key = (key or "").strip()
    if not (8 <= len(key) <= 64):
        raise TilikError("idempotency key wajib 8-64 karakter")
    old = db.scalar(select(TilikSubmissionEvent).where(
        TilikSubmissionEvent.idempotency_key == key))
    if old is not None:
        if old.tilik_id != rec.id or old.status != result:
            raise TilikConflict("idempotency key sudah dipakai untuk hasil berbeda")
        return {"idempotent": True, "event_id": old.id, "status": old.status}
    now = utcnow()
    db.refresh(rec)
    if rec.claimed_by != user_id or rec.claimed_until is None or rec.claimed_until <= now:
        raise TilikConflict("klaim pengiriman aktif milik sendiri wajib")
    if rec.status_investigasi != "siap_dikirim":
        raise TilikConflict("kandidat belum berada di antrean siap kirim")
    cand = db.get(Candidate, rec.candidate_id)
    _guard_profile(cand, profile)
    if cand is not None:
        sync_from_candidate(rec, cand)
        db.flush()
    if rec.status_review != "disetujui" or cand is None \
            or cand.status not in SENDABLE_CANDIDATE:
        raise TilikConflict("persetujuan Sidik tidak lagi berlaku; pengiriman diblokir")
    if _duplikat(rec) or rec.status_verifikasi_resmi == "ditolak":
        raise TilikConflict("kandidat berstatus duplikat/ditolak; pengiriman diblokir")
    check = integritas.verify_candidate(db, cand, user_id=user_id, data_dir=None)
    if not check["layak"]:
        integritas.revoke_if_invalid(db, cand, user_id=user_id, data_dir=None)
        db.commit()  # jangan rollback pencabutan saat pengiriman gagal
        raise TilikIntegrityError(check["alasan"])
    target = SEND_RESULTS[result]
    try:
        with db.begin_nested():
            db.add(TilikSubmissionEvent(tilik_id=rec.id, candidate_id=rec.candidate_id,
                                        user_id=user_id, aksi="kirim", status=result,
                                        idempotency_key=key, catatan=catatan[:1000]))
            db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise TilikConflict("kandidat sudah pernah dikirim (konflik atomik)") from exc
    with db.no_autoflush:
        stmt = update(TilikRecord).where(
            TilikRecord.id == rec.id, TilikRecord.claimed_by == user_id,
            TilikRecord.claimed_until > now, TilikRecord.status_investigasi == "siap_dikirim",
            TilikRecord.status_review == "disetujui",
            TilikRecord.candidate_id.in_(_sendable_candidate_ids()),
            TilikRecord.status_duplikasi_internal.notin_(DUPLICATE_INTERNAL),
            TilikRecord.status_duplikasi_global != "duplikat",
            TilikRecord.status_verifikasi_resmi.notin_(("duplikat", "ditolak")))
        if result == "terkirim":
            stmt = stmt.where(TilikRecord.status_pengiriman != "dikirim_manual")
        res = db.execute(stmt.values(status_pengiriman=target, claimed_by=None,
                                     claimed_until=None).execution_options(
                                         synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        raise TilikConflict("status/klaim berubah; muat ulang")
    if result == "terkirim":
        moved = db.execute(update(Candidate).where(
            Candidate.id == cand.id,
            Candidate.status == "disetujui_dilaporkan").values(
                status="sudah_dilaporkan").execution_options(
                    synchronize_session=False))
        if moved.rowcount != 1:
            db.rollback()
            raise TilikConflict("kandidat berubah; pengiriman dibatalkan")
        db.add(Review(candidate_id=cand.id, user_id=user_id,
                      dari_status="disetujui_dilaporkan", ke_status="sudah_dilaporkan",
                      alasan="pengiriman manual dicatat di Tilik",
                      catatan=f"idempotency={key}"))
        db.refresh(cand)
    db.refresh(rec)
    refresh_priority(db, rec, cand)
    audit_fn(db, "tilik", "catat_pengiriman", subjek=f"cand#{rec.candidate_id}",
             detail={"hasil": result, "idempotency_key": key[:12]}, user_id=user_id)
    db.commit()
    return {"idempotent": False, "status": target, "event_id": db.scalar(select(
        TilikSubmissionEvent.id).where(TilikSubmissionEvent.idempotency_key == key))}


def take_backup(db: Session, user_id: int, data_dir: str | None = None,
                profile: str | None = None) -> dict:
    rows = db.execute(select(TilikRecord, Candidate).join(
        Candidate, Candidate.id == TilikRecord.candidate_id).where(
            TilikRecord.status_investigasi == "kandidat_cadangan",
            TilikRecord.status_review == "disetujui",
            TilikRecord.status_pengiriman == "belum_dikirim",
            TilikRecord.status_duplikasi_internal.notin_(DUPLICATE_INTERNAL),
            TilikRecord.status_duplikasi_global != "duplikat",
            TilikRecord.status_verifikasi_resmi.notin_(("valid", "ditolak", "duplikat")),
            Candidate.status.in_(SENDABLE_CANDIDATE),
        ).order_by(TilikRecord.priority_score.desc(), TilikRecord.id)).all()
    for rec, cand in rows:
        if cand.simulasi and profile != "simulasi":
            continue
        sync_from_candidate(rec, cand)
        db.flush()
        if rec.status_review != "disetujui" or cand.status not in SENDABLE_CANDIDATE:
            continue
        check = integritas.verify_candidate(db, cand, user_id=user_id, data_dir=data_dir)
        if not check["layak"]:
            continue
        now = utcnow()
        res = db.execute(update(TilikRecord).where(
            TilikRecord.id == rec.id,
            TilikRecord.status_investigasi == "kandidat_cadangan",
            TilikRecord.status_review == "disetujui",
            TilikRecord.status_pengiriman == "belum_dikirim",
            TilikRecord.status_duplikasi_internal.notin_(DUPLICATE_INTERNAL),
            TilikRecord.status_duplikasi_global != "duplikat",
            TilikRecord.status_verifikasi_resmi.notin_(("valid", "ditolak", "duplikat")),
            TilikRecord.candidate_id.in_(_sendable_candidate_ids()),
            or_(TilikRecord.claimed_by.is_(None), TilikRecord.claimed_until.is_(None),
                TilikRecord.claimed_until < now),
        ).values(status_investigasi="siap_dikirim",
                 claimed_by=user_id, claimed_until=now + CLAIM_TTL))
        if res.rowcount != 1:
            db.expire(rec)
            continue
        db.refresh(rec)
        refresh_priority(db, rec, cand)
        audit_fn(db, "tilik", "ambil_cadangan", subjek=f"cand#{cand.id}",
                 detail={"cadangan": True, "fence_until": rec.claimed_until.isoformat()},
                 user_id=user_id)
        return serialize_record(db, rec)
    raise TilikError("tidak ada kandidat cadangan yang lolos pemeriksaan")


def lacak_riwayat(db: Session, rec: TilikRecord) -> dict:
    checks = db.scalars(select(TilikOfficialCheck).where(
        TilikOfficialCheck.tilik_id == rec.id).order_by(TilikOfficialCheck.id.desc())).all()
    events = db.scalars(select(TilikSubmissionEvent).where(
        TilikSubmissionEvent.tilik_id == rec.id).order_by(TilikSubmissionEvent.id.desc())).all()
    reviews = db.scalars(select(Review).where(
        Review.candidate_id == rec.candidate_id).order_by(Review.id.desc()).limit(50)).all()
    return {
        "pemeriksaan_resmi": [{
            "status_duplikasi_global": c.status_duplikasi_global,
            "status_verifikasi_resmi": c.status_verifikasi_resmi,
            "alasan": c.alasan, "sumber": c.sumber, "sumber_jenis": c.sumber_jenis,
            "diperiksa_at": c.diperiksa_at.isoformat() if c.diperiksa_at else None,
        } for c in checks],
        "pengiriman": [{
            "aksi": e.aksi, "status": e.status, "catatan": e.catatan,
            "idempotency_key": (e.idempotency_key or "")[-8:],
            "created_at": e.created_at.isoformat() if e.created_at else None,
        } for e in events],
        "review_sidik": [{
            "dari": r.dari_status, "ke": r.ke_status, "alasan": r.alasan,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        } for r in reviews],
    }


def _average(values: list[float]) -> float | None:
    values = [v for v in values if v >= 0]
    return round(sum(values) / len(values), 2) if values else None


def _count(condition) -> object:
    return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)


def pantau_ringkasan(db: Session) -> dict:
    rintis_sync(db)
    counts = db.execute(select(
        func.count(TilikRecord.id),
        _count(TilikRecord.status_duplikasi_internal == "unik"),
        _count(TilikRecord.status_investigasi.in_(("disetujui", "siap_dikirim"))),
        _count(and_(
            TilikRecord.status_investigasi == "siap_dikirim",
            TilikRecord.status_pengiriman.in_(("belum_dikirim", "pengiriman_gagal")),
            TilikRecord.status_review == "disetujui",
            TilikRecord.candidate_id.in_(_sendable_candidate_ids()),
            TilikRecord.status_duplikasi_internal.notin_(DUPLICATE_INTERNAL),
            TilikRecord.status_duplikasi_global != "duplikat",
            TilikRecord.status_verifikasi_resmi.notin_(("duplikat", "ditolak")))),
        _count(TilikRecord.status_investigasi == "kandidat_cadangan"),
        _count(TilikRecord.status_pengiriman == "dikirim_manual"),
        _count(TilikRecord.status_pengiriman.in_((
            "sedang_dikirim_operator", "menunggu_hasil", "pengiriman_tidak_pasti"))),
        _count(and_(TilikRecord.status_verifikasi_resmi == "valid",
                    TilikRecord.status_duplikasi_global != "duplikat")),
        _count(and_(TilikRecord.status_verifikasi_resmi == "ditolak",
                    TilikRecord.status_duplikasi_global != "duplikat")),
        _count(or_(TilikRecord.status_verifikasi_resmi == "duplikat",
                   TilikRecord.status_duplikasi_global == "duplikat")),
    )).one()
    total, unik, disetujui, siap, cadangan, terkirim, menunggu, valid, ditolak, dup = (
        int(value or 0) for value in counts)
    known = valid + ditolak + dup
    rate = round(dup / known, 4) if known else None

    inv_times = [((inv.finished_at - inv.started_at).total_seconds())
                 for inv in db.scalars(select(Investigation).where(
                     Investigation.finished_at.is_not(None))).all()
                 if inv.started_at and inv.finished_at and inv.finished_at >= inv.started_at]
    review_rows = db.scalars(select(Review).order_by(Review.candidate_id, Review.id)).all()
    review_times: list[float] = []
    last_by_candidate: dict[int, object] = {}
    approval_to_send: list[float] = []
    for row in review_rows:
        previous = last_by_candidate.get(row.candidate_id)
        if (row.user_id is not None and row.ke_status in ("disetujui_dilaporkan", "ditolak")
                and previous is not None and row.created_at >= previous.created_at):
            review_times.append((row.created_at - previous.created_at).total_seconds())
        last_by_candidate[row.candidate_id] = row
    approvals = {}
    for row in review_rows:
        if row.ke_status == "disetujui_dilaporkan":
            approvals.setdefault(row.candidate_id, row.created_at)
    for event in db.scalars(select(TilikSubmissionEvent).where(
            TilikSubmissionEvent.aksi == "kirim", TilikSubmissionEvent.status == "terkirim")
            .order_by(TilikSubmissionEvent.id)).all():
        if event.candidate_id in approvals and event.created_at >= approvals[event.candidate_id]:
            approval_to_send.append((event.created_at - approvals[event.candidate_id]).total_seconds())
    return {
        "total_kandidat": total, "unik_internal": unik, "disetujui": disetujui,
        "siap_dikirim": siap, "cadangan": cadangan, "terkirim": terkirim,
        "menunggu": menunggu, "valid_resmi": valid, "ditolak_resmi": ditolak,
        "duplikat_resmi": dup, "belum_diketahui_resmi": total - known,
        "tingkat_duplikasi": rate,
        "rata2_investigasi_s": _average(inv_times),
        "rata2_review_manusia_s": _average(review_times),
        "rata2_persetujuan_ke_kirim_s": _average(approval_to_send),
        "poin_resmi": None,
        "catatan": "Tidak ada prediksi poin. Poin aktual hanya dari ketentuan/putusan panitia.",
    }
