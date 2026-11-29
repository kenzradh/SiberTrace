"""Model ORM SiberTrace (SQLite; PostgreSQL siap lewat SQLAlchemy)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import (Boolean, CheckConstraint, DateTime, Float, ForeignKey,
                        Index, Integer, String, Text, UniqueConstraint, create_engine,
                        event, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_token() -> str:
    return secrets.token_hex(32)


# --- Konstanta domain -------------------------------------------------------

CANDIDATE_STATUSES = [
    "kandidat_baru", "menunggu_pemeriksaan", "sedang_dianalisis",
    "butuh_bukti_tambahan", "terindikasi_ilegal", "menunggu_validasi_manusia",
    "disetujui_dilaporkan", "tidak_cukup_bukti", "duplikat", "ditolak",
    "sudah_dilaporkan",
]

# Transisi yang diizinkan (manusia + mesin). Mesin hanya memakai:
# kandidat_baru -> menunggu_pemeriksaan (setelah pipeline) dan impor->duplikat.
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "kandidat_baru": {"menunggu_pemeriksaan", "duplikat", "ditolak"},
    "menunggu_pemeriksaan": {"sedang_dianalisis", "butuh_bukti_tambahan", "duplikat", "ditolak", "kandidat_baru"},
    "sedang_dianalisis": {"butuh_bukti_tambahan", "terindikasi_ilegal", "menunggu_validasi_manusia", "tidak_cukup_bukti", "ditolak"},
    "butuh_bukti_tambahan": {"sedang_dianalisis", "menunggu_pemeriksaan", "ditolak", "duplikat"},
    "terindikasi_ilegal": {"menunggu_validasi_manusia", "sedang_dianalisis", "ditolak"},
    "menunggu_validasi_manusia": {"disetujui_dilaporkan", "tidak_cukup_bukti", "sedang_dianalisis", "ditolak"},
    "disetujui_dilaporkan": {"sudah_dilaporkan", "menunggu_validasi_manusia"},
    "tidak_cukup_bukti": {"sedang_dianalisis", "menunggu_pemeriksaan", "ditolak", "duplikat"},
    "duplikat": {"kandidat_baru"},
    "ditolak": {"kandidat_baru"},
    "sudah_dilaporkan": set(),
}

ILLEGAL_CATEGORIES = {"judol", "pinjol_ilegal", "penipuan", "phishing"}
ALL_CATEGORIES = ILLEGAL_CATEGORIES | {"netral", "konteks_non_komersial"}

STAGES = ["sisir", "jejak", "nalar", "bukti"]
NON_BLOCKING_STAGES = {"jejak", "bukti"}  # gagal tidak menghentikan pipeline
JOB_STATUSES = ["antrian", "berjalan", "selesai", "gagal", "dibatalkan", "diatur_ulang"]

REPORT_STATUSES = ["draft", "siap_kirim", "dikirim_manual", "tutup"]
OFFICIAL_STATUSES = ["belum_dikirim", "menunggu_penilaian", "valid", "ditolak", "duplikat"]

# --- Tilik: status dipisah agar keputusan internal tidak tercampur hasil panitia.
TILIK_INTERNAL_STATUSES = [
    "kandidat_baru", "menunggu_investigasi", "sedang_diperiksa",
    "butuh_bukti_tambahan", "menunggu_validasi_manusia", "disetujui",
    "ditolak", "kandidat_cadangan", "siap_dikirim",
]
TILIK_SUBMISSION_STATUSES = [
    "belum_dikirim", "sedang_dikirim_operator", "dikirim_manual",
    "menunggu_hasil", "pengiriman_gagal", "pengiriman_tidak_pasti",
]
TILIK_DUPLICATE_STATUSES = [
    "belum_diperiksa", "unik", "perlu_review", "kemiripan_konten",
    "duplikat_internal", "duplikat_aturan_kompetisi",
]
TILIK_GLOBAL_DUPLICATE_STATUSES = [
    "belum_diketahui", "tidak_duplikat", "duplikat",
]
TILIK_REVIEW_STATUSES = [
    "belum_direview", "menunggu", "disetujui", "ditolak",
]
TILIK_RESMI_STATUSES = ["belum_diketahui", "menunggu", "valid", "ditolak", "duplikat"]
TILIK_QUEUES = [
    "investigasi", "review_manusia", "siap_kirim", "cadangan", "duplikat",
    "ditolak", "menunggu_verifikasi", "valid",
]

ROLE_PERMS = {
    "admin": {"*"},
    "analyst": {"kendali:read", "jelajah:read", "jelajah:write", "pipeline:run",
                "sidik:read", "bukti:read", "bukti:write", "lapor:read",
                "rekam:read", "settings:read", "tilik:read",
                "rintis:read", "rintis:write", "lacak:read", "lacak:write",
                "mata:read", "mata:write", "pantau:read",
                "operasi:read", "operasi:manage"},
    "reviewer": {"kendali:read", "jelajah:read", "sidik:read", "sidik:review",
                 "bukti:read", "bukti:write", "lapor:read", "rekam:read",
                 "settings:read", "tilik:read",
                 "lacak:read", "mata:read", "pantau:read", "operasi:read"},
    "operator": {"kendali:read", "jelajah:read", "sidik:read", "bukti:read",
                 "lapor:read", "lapor:manage", "rekam:read",
                 "tilik:read", "tilik:manage", "tilik:official",
                 "rintis:read", "lacak:read", "mata:read",
                 "pantau:read", "pantau:manage", "operasi:read"},
}

# Status laporan yang dianggap aktif (satu kandidat hanya boleh ada di satu
# laporan aktif; riwayat laporan lama tetap tersimpan).
ACTIVE_REPORT_STATUSES = {"draft", "siap_kirim", "dikirim_manual"}


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(16), default="analyst")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    def __init__(self, username: str, password: str, role: str = "analyst"):
        super().__init__()
        self.username = username
        self.role = role
        salt = secrets.token_bytes(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 210_000)
        self.password_hash = f"pbkdf2$210000${salt.hex()}${dk.hex()}"

    def check_password(self, password: str) -> bool:
        try:
            _alg, iters, salt, hx = self.password_hash.split("$")
            dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        except (ValueError, AttributeError):
            return False
        return hmac.compare_digest(dk.hex(), hx)


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LoginAttemptState(Base):
    __tablename__ = "login_attempts"
    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    ip: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_attempt_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    nama: Mapped[str] = mapped_column(String(128))
    jenis: Mapped[str] = mapped_column(String(24), default="manual")
    ketentuan: Mapped[str] = mapped_column(Text, default="")
    tanggal_periksa_ketentuan: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    kuota_harian: Mapped[int] = mapped_column(Integer, default=200)
    used_today: Mapped[int] = mapped_column(Integer, default=0)
    tanggal_reset: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    def can_use(self, n: int = 1) -> bool:
        if self.tanggal_reset < utcnow():
            self.used_today = 0
            self.tanggal_reset = utcnow()
        if not self.enabled:
            return False
        return self.used_today + n <= self.kuota_harian

    def consume(self, n: int = 1):
        if self.tanggal_reset < utcnow():
            self.used_today = 0
            self.tanggal_reset = utcnow()
        self.used_today += n


class Domain(Base):
    __tablename__ = "domains"
    id: Mapped[int] = mapped_column(primary_key=True)
    host: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String(24), default="tidak_teriksa")
    catatan: Mapped[str] = mapped_column(Text, default="")


class Candidate(Base):
    __tablename__ = "candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    url_asli: Mapped[str] = mapped_column(String(512))
    url_normatif: Mapped[str] = mapped_column(String(512), index=True)
    host: Mapped[str] = mapped_column(String(255), index=True)
    path: Mapped[str] = mapped_column(String(512), default="")
    dedupe_key: Mapped[str] = mapped_column(String(768), unique=True, index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id"), nullable=True)
    kategori_andaian: Mapped[str | None] = mapped_column(String(32), nullable=True)
    simulasi: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(32), default="kandidat_baru", index=True)
    prioritas: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    flag_kemiripan: Mapped[bool] = mapped_column(Boolean, default=False)
    title_hash: Mapped[str] = mapped_column(String(16), default="", index=True)
    catatan: Mapped[str] = mapped_column(Text, default="")
    claimed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    scans: Mapped[list["ScanResult"]] = relationship(back_populates="candidate")
    risk_scores: Mapped[list["RiskScore"]] = relationship(back_populates="candidate")
    evidence: Mapped[list["Evidence"]] = relationship(back_populates="candidate")
    reviews: Mapped[list["Review"]] = relationship(back_populates="candidate")


class Investigation(Base):
    __tablename__ = "investigations"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), unique=True, index=True)
    pipeline_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="belum_dimulai")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    catatan: Mapped[str] = mapped_column(Text, default="")

    candidate: Mapped[Candidate] = relationship()
    jobs: Mapped[list["Job"]] = relationship(back_populates="investigation")


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    investigation_id: Mapped[int] = mapped_column(ForeignKey("investigations.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    stage: Mapped[str] = mapped_column(String(16))
    pipeline_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="antrian", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    lease_owner: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    mulai: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    selesai: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("investigation_id", "stage", "pipeline_version", name="uq_job_stage"),
        CheckConstraint("stage IN ('sisir','jejak','nalar','bukti')", name="ck_job_stage"),
    )

    investigation: Mapped[Investigation] = relationship(back_populates="jobs")
    candidate: Mapped[Candidate] = relationship()


class ScanResult(Base):
    __tablename__ = "scan_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    stage: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(24), default="sukses")  # sukses|gagal|tidak_tersedia
    data: Mapped[str] = mapped_column(Text, default="{}")  # JSON
    mulai: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    selesai: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    candidate: Mapped[Candidate] = relationship(back_populates="scans")


class DomainFact(Base):
    __tablename__ = "domain_facts"
    id: Mapped[int] = mapped_column(primary_key=True)
    domain_id: Mapped[int] = mapped_column(ForeignKey("domains.id"), index=True)
    fact_type: Mapped[str] = mapped_column(String(32))  # registrasi, dns, tls, http
    value: Mapped[str] = mapped_column(Text, default="")
    sumber: Mapped[str] = mapped_column(String(128), default="")
    terverifikasi: Mapped[bool] = mapped_column(Boolean, default=False)
    catatan: Mapped[str] = mapped_column(Text, default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AIAnalysis(Base):
    __tablename__ = "ai_analyses"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64), default="")
    prompt_version: Mapped[str] = mapped_column(String(16), default="v1")
    input_hash: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="sukses")  # sukses|error|diabaikan
    kategori: Mapped[str | None] = mapped_column(String(32), nullable=True)
    keyakinan: Mapped[float | None] = mapped_column(Float, nullable=True)
    alasan: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text, default="[]")
    token_in: Mapped[int] = mapped_column(Integer, default=0)
    token_out: Mapped[int] = mapped_column(Integer, default=0)
    durasi_ms: Mapped[int] = mapped_column(Integer, default=0)
    injection_suspect: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RiskScore(Base):
    __tablename__ = "risk_scores"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    pipeline_version: Mapped[int] = mapped_column(Integer, default=1)
    kategori: Mapped[str] = mapped_column(String(32), default="netral")
    total: Mapped[int] = mapped_column(Integer, default=0)  # 0-100 skor indikasi risiko
    komponen: Mapped[str] = mapped_column(Text, default="{}")  # JSON per komponen
    alasan: Mapped[str] = mapped_column(Text, default="[]")  # JSON daftar alasan
    evidence_ref: Mapped[str] = mapped_column(Text, default="[]")  # JSON potongan teks
    ai_aktif: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    candidate: Mapped[Candidate] = relationship(back_populates="risk_scores")


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    jenis: Mapped[str] = mapped_column(String(24))  # teks, snapshot_html, meta, ocr, domain_facts
    judul: Mapped[str] = mapped_column(String(256), default="")
    konten_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    konten_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    hash_sha256: Mapped[str] = mapped_column(String(64), index=True)
    sumber: Mapped[str] = mapped_column(String(512), default="")  # URL asal
    metode: Mapped[str] = mapped_column(String(32), default="")  # fixture|fetch|ocr|manual
    dikumpulkan_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    retensi_hari: Mapped[int] = mapped_column(Integer, default=365)
    pii_dimasking: Mapped[bool] = mapped_column(Boolean, default=False)
    catatan: Mapped[str] = mapped_column(Text, default="")
    lengkap: Mapped[bool] = mapped_column(Boolean, default=True)
    pipeline_version: Mapped[int] = mapped_column(Integer, default=1)
    integrity_status: Mapped[str] = mapped_column(String(24), default="belum_diperiksa")
    integrity_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    candidate: Mapped[Candidate] = relationship(back_populates="evidence")
    checks: Mapped[list["EvidenceCheck"]] = relationship(back_populates="evidence")


class EvidenceCheck(Base):
    """Riwayat pemeriksaan integritas bukti (append-only secara praktik)."""
    __tablename__ = "evidence_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    evidence_id: Mapped[int] = mapped_column(ForeignKey("evidence.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    status: Mapped[str] = mapped_column(String(16))  # valid|invalid|hilang
    hash_expected: Mapped[str] = mapped_column(String(64), default="")
    hash_actual: Mapped[str] = mapped_column(String(64), default="")
    checked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    catatan: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    evidence: Mapped[Evidence] = relationship(back_populates="checks")


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    dari_status: Mapped[str] = mapped_column(String(32))
    ke_status: Mapped[str] = mapped_column(String(32))
    alasan: Mapped[str] = mapped_column(Text, default="")
    catatan: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    candidate: Mapped[Candidate] = relationship(back_populates="reviews")


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    judul: Mapped[str] = mapped_column(String(256))
    dibuat_oleh: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(24), default="draft")
    catatan: Mapped[str] = mapped_column(Text, default="")
    status_resmi: Mapped[str | None] = mapped_column(String(32), nullable=True)
    alasan_resmi: Mapped[str | None] = mapped_column(Text, nullable=True)
    hasil_verifikasi_diimpor_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    claimed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dibuat_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    dikirim_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    items: Mapped[list["ReportItem"]] = relationship(back_populates="report")


class ReportItem(Base):
    __tablename__ = "report_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    urutan: Mapped[int] = mapped_column(Integer, default=1)
    url: Mapped[str] = mapped_column(String(512))
    catatan: Mapped[str] = mapped_column(Text, default="")
    dikirim_manual_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    active_claim: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    status_resmi: Mapped[str | None] = mapped_column(String(32), nullable=True)
    alasan_resmi: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("report_id", "candidate_id", name="uq_report_item"),
        # Constraint DB: satu kandidat hanya boleh berada di satu laporan aktif.
        Index("uq_report_item_active_candidate", "candidate_id", unique=True,
              sqlite_where=text("active_claim = 1")),
    )

    report: Mapped[Report] = relationship(back_populates="items")


class TilikRecord(Base):
    """Rekaman Tilik satu kandidat; semua status dipisah menurut sumbernya."""
    __tablename__ = "tilik_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), unique=True,
                                              index=True)
    simulasi: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(768), default="", index=True)
    content_fingerprint: Mapped[str] = mapped_column(String(32), default="")
    status_investigasi: Mapped[str] = mapped_column(String(32), default="kandidat_baru",
                                                    index=True)
    status_pengiriman: Mapped[str] = mapped_column(String(32), default="belum_dikirim",
                                                   index=True)
    status_duplikasi_internal: Mapped[str] = mapped_column(
        String(32), default="belum_diperiksa", index=True)
    status_duplikasi_global: Mapped[str] = mapped_column(
        String(32), default="belum_diketahui", index=True)
    status_pemblokiran_resmi: Mapped[str] = mapped_column(
        String(24), default="belum_diketahui")
    status_verifikasi_resmi: Mapped[str] = mapped_column(
        String(32), default="belum_diketahui", index=True)
    status_review: Mapped[str] = mapped_column(String(32), default="belum_direview")
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_score: Mapped[float] = mapped_column(Float, default=0.0)
    freshness_score: Mapped[float] = mapped_column(Float, default=0.0)
    relationship_score: Mapped[float] = mapped_column(Float, default=0.0)
    duplicate_risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    priority_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    priority_components: Mapped[str] = mapped_column(Text, default="{}")
    priority_version: Mapped[str] = mapped_column(String(16), default="v1")
    last_internal_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_official_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    official_source: Mapped[str] = mapped_column(String(256), default="")
    official_checked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"),
                                                            nullable=True)
    claimed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    catatan: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class TilikObservation(Base):
    """Bukti kandidat pernah ditemukan anggota tertentu (deteksi lintas anggota)."""
    __tablename__ = "tilik_observations"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    url_asli: Mapped[str] = mapped_column(String(512), default="")
    sumber: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint("candidate_id", "user_id", name="uq_tilik_observation_member"),
    )


class TilikOfficialCheck(Base):
    """Hasil verifikasi resmi panitia; sumber dan waktu selalu dicatat."""
    __tablename__ = "tilik_official_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    tilik_id: Mapped[int | None] = mapped_column(ForeignKey("tilik_records.id"),
                                                 nullable=True, index=True)
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("candidates.id"),
                                                     nullable=True, index=True)
    url: Mapped[str] = mapped_column(String(512), default="")
    status_duplikasi_global: Mapped[str] = mapped_column(
        String(32), default="belum_diketahui")
    status_verifikasi_resmi: Mapped[str] = mapped_column(
        String(32), default="belum_diketahui")
    status_pemblokiran_resmi: Mapped[str] = mapped_column(
        String(24), default="belum_diketahui")
    alasan: Mapped[str] = mapped_column(Text, default="")
    sumber: Mapped[str] = mapped_column(String(256), default="")
    sumber_jenis: Mapped[str] = mapped_column(String(16), default="manual")
    external_ref: Mapped[str] = mapped_column(String(128), default="")
    data_mentah: Mapped[str] = mapped_column(Text, default="{}")
    diperiksa_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    diimpor_oleh: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (
        Index("uq_tilik_official_ref", "sumber", "external_ref", unique=True,
              sqlite_where=text("external_ref != ''"),
              postgresql_where=text("external_ref != ''")),
    )


class TilikSubmissionEvent(Base):
    """Jejak klaim/pengiriman manual; idempotency key mencegah kirim ganda."""
    __tablename__ = "tilik_submission_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    tilik_id: Mapped[int] = mapped_column(ForeignKey("tilik_records.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    aksi: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(24), default="info", index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True,
                                                        unique=True, index=True)
    catatan: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    __table_args__ = (
        Index("uq_tilik_successful_send", "candidate_id", unique=True,
              sqlite_where=text("aksi = 'kirim' AND status = 'terkirim'"),
              postgresql_where=text("aksi = 'kirim' AND status = 'terkirim'")),
    )


class AIProvider(Base):
    __tablename__ = "ai_providers"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(32), unique=True)
    nama: Mapped[str] = mapped_column(String(64))
    tipe: Mapped[str] = mapped_column(String(16), default="api")  # lokal|api|offline
    endpoint: Mapped[str] = mapped_column(String(256), default="")
    model: Mapped[str] = mapped_column(String(64), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    catatan: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Katalog provider AI (P0). Nilai sensitif tidak pernah diserialisasi ke API.
    koneksi: Mapped[str] = mapped_column(String(16), default="openai")  # openai|lokal|native|offline
    auth_mode: Mapped[str] = mapped_column(String(16), default="bearer")  # bearer|none|env
    api_key_enc: Mapped[str] = mapped_column(Text, default="")
    api_key_env: Mapped[str] = mapped_column(String(64), default="")
    key_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    timeout_s: Mapped[float] = mapped_column(Float, default=30.0)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=2)
    max_input_tokens: Mapped[int] = mapped_column(Integer, default=4000)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=256)
    budget_daily_tokens: Mapped[int] = mapped_column(Integer, default=200_000)
    budget_monthly_tokens: Mapped[int] = mapped_column(Integer, default=0)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_test_status: Mapped[str] = mapped_column(String(24), default="belum")
    last_test_latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AIModel(Base):
    __tablename__ = "ai_models"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("ai_providers.id"), index=True)
    model_id: Mapped[str] = mapped_column(String(128))
    display_name: Mapped[str] = mapped_column(String(128), default="")
    capabilities: Mapped[str] = mapped_column(Text, default="{}")
    context_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    output_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(16), default="discovery")  # discovery|manual
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        UniqueConstraint("provider_id", "model_id", name="uq_ai_model_provider_model"),
    )


class RintisRun(Base):
    """Satu eksekusi penemuan domain. Checkpoint disimpan agar dapat dilanjutkan."""
    __tablename__ = "rintis_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    adapter: Mapped[str] = mapped_column(String(32), index=True)
    mode: Mapped[str] = mapped_column(String(16), default="simulasi")
    status: Mapped[str] = mapped_column(String(16), default="berjalan", index=True)
    params: Mapped[str] = mapped_column(Text, default="{}")
    cursor: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    diterima: Mapped[int] = mapped_column(Integer, default=0)
    ditolak: Mapped[int] = mapped_column(Integer, default=0)
    duplikat: Mapped[int] = mapped_column(Integer, default=0)
    candidate_ids: Mapped[str] = mapped_column(Text, default="[]")
    checkpoint: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True,
                                                          default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RintisDomain(Base):
    """Domain publik yang ditemukan, termasuk provenance dan tanggal registrasi."""
    __tablename__ = "rintis_domains"
    id: Mapped[int] = mapped_column(primary_key=True)
    host: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    registrable: Mapped[str] = mapped_column(String(255), default="", index=True)
    tld: Mapped[str] = mapped_column(String(32), default="")
    registration_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String(24), default="baru", index=True)
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("candidates.id"),
                                                     nullable=True, index=True)
    provenance_source: Mapped[str] = mapped_column(String(128), default="")
    provenance_ref: Mapped[str] = mapped_column(String(512), default="")
    provenance_license: Mapped[str] = mapped_column(String(256), default="")
    last_run_id: Mapped[int | None] = mapped_column(ForeignKey("rintis_runs.id"),
                                                    nullable=True)
    catatan: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class RintisCheck(Base):
    """Riwayat pemeriksaan tiap domain pada tiap eksekusi Rintis."""
    __tablename__ = "rintis_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("rintis_runs.id"), index=True)
    domain_id: Mapped[int | None] = mapped_column(ForeignKey("rintis_domains.id"),
                                                  nullable=True, index=True)
    host: Mapped[str] = mapped_column(String(255), index=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    reason: Mapped[str] = mapped_column(String(512), default="")
    registration_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    provenance_source: Mapped[str] = mapped_column(String(128), default="")
    provenance_ref: Mapped[str] = mapped_column(String(512), default="")
    raw: Mapped[str] = mapped_column(Text, default="{}")
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class LacakRelation(Base):
    """Korelasi kandidat baru dengan domain yang diblokir sumber resmi."""
    __tablename__ = "lacak_relations"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    blocked_candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"),
                                                      index=True)
    verdict: Mapped[str] = mapped_column(String(24), default="tidak_terkait", index=True)
    relationship_score: Mapped[float] = mapped_column(Float, default=0.0)
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_score: Mapped[float] = mapped_column(Float, default=0.0)
    signal_groups: Mapped[int] = mapped_column(Integer, default=0)
    signals: Mapped[str] = mapped_column(Text, default="[]")
    explanation: Mapped[str] = mapped_column(Text, default="[]")
    review_status: Mapped[str] = mapped_column(String(24), default="belum_direview")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (
        UniqueConstraint("candidate_id", "blocked_candidate_id", name="uq_lacak_pair"),
    )


class LacakEvidence(Base):
    """Bukti yang mendukung satu relasi Lacak (bukan sekadar skor)."""
    __tablename__ = "lacak_evidence"
    id: Mapped[int] = mapped_column(primary_key=True)
    relation_id: Mapped[int] = mapped_column(ForeignKey("lacak_relations.id"), index=True)
    jenis: Mapped[str] = mapped_column(String(32))
    rujukan: Mapped[str] = mapped_column(String(512), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    hash_sha256: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PantauCase(Base):
    __tablename__ = "pantau_cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    judul: Mapped[str] = mapped_column(String(256))
    deskripsi: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="terbuka", index=True)
    prioritas: Mapped[int] = mapped_column(Integer, default=2)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PantauWatch(Base):
    __tablename__ = "pantau_watches"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("pantau_cases.id"),
                                                nullable=True, index=True)
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("candidates.id"),
                                                     nullable=True, index=True)
    host: Mapped[str] = mapped_column(String(255), default="", index=True)
    target_type: Mapped[str] = mapped_column(String(16), default="kandidat")
    alasan: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="aktif", index=True)
    interval_hours: Mapped[int] = mapped_column(Integer, default=24)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True,
                                                           index=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    official_block_status: Mapped[str] = mapped_column(String(24),
                                                       default="belum_diketahui")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (
        UniqueConstraint("candidate_id", "case_id", name="uq_pantau_watch_target"),
    )


class PantauCheck(Base):
    __tablename__ = "pantau_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    watch_id: Mapped[int] = mapped_column(ForeignKey("pantau_watches.id"), index=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    mode: Mapped[str] = mapped_column(String(16), default="simulasi")
    status: Mapped[str] = mapped_column(String(24), default="selesai", index=True)
    official_block_status: Mapped[str] = mapped_column(String(24),
                                                       default="belum_diketahui")
    result: Mapped[str] = mapped_column(Text, default="{}")
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class PantauNotification(Base):
    __tablename__ = "pantau_notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("pantau_cases.id"),
                                                nullable=True, index=True)
    watch_id: Mapped[int | None] = mapped_column(ForeignKey("pantau_watches.id"),
                                                 nullable=True, index=True)
    level: Mapped[str] = mapped_column(String(16), default="info")
    judul: Mapped[str] = mapped_column(String(256), default="")
    pesan: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="baru", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class OperationRun(Base):
    """Satu pusat operasi: Rintis→Lacak→Pantau + pipeline kandidat terpusat."""
    __tablename__ = "operation_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    nama: Mapped[str] = mapped_column(String(128))
    profile: Mapped[str] = mapped_column(String(16), default="simulasi")
    mode: Mapped[str] = mapped_column(String(16), default="simulasi")
    status: Mapped[str] = mapped_column(String(16), default="draf", index=True)
    current_stage: Mapped[str] = mapped_column(String(24), default="")
    config: Mapped[str] = mapped_column(Text, default="{}")
    limits: Mapped[str] = mapped_column(Text, default="{}")
    checkpoint: Mapped[str] = mapped_column(Text, default="{}")
    stats: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    claim_token: Mapped[str] = mapped_column(String(64), default="", server_default="")
    claim_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class OperationMember(Base):
    """Keanggotaan kandidat per operasi tanpa membuat bank kandidat kedua."""
    __tablename__ = "operation_members"
    id: Mapped[int] = mapped_column(primary_key=True)
    operation_id: Mapped[int] = mapped_column(ForeignKey("operation_runs.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    pipeline_version: Mapped[str] = mapped_column(String(32), default="")
    pipeline_pending_version: Mapped[str] = mapped_column(String(32), default="")
    lacak_version: Mapped[str] = mapped_column(String(32), default="")
    lacak_pending_version: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("operation_id", "candidate_id", name="uq_operation_member"),)


class OperationEvent(Base):
    __tablename__ = "operation_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    operation_id: Mapped[int] = mapped_column(ForeignKey("operation_runs.id"), index=True)
    stage: Mapped[str] = mapped_column(String(24), index=True)
    status: Mapped[str] = mapped_column(String(16), default="info")
    detail: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    modul: Mapped[str] = mapped_column(String(32), index=True)
    aksi: Mapped[str] = mapped_column(String(64), index=True)
    subjek: Mapped[str] = mapped_column(String(256), default="")
    detail: Mapped[str] = mapped_column(Text, default="{}")
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SecurityEvent(Base):
    __tablename__ = "security_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    jenis: Mapped[str] = mapped_column(String(32), index=True)  # login_gagal, rate_limit, ssrf_block, ...
    detail: Mapped[str] = mapped_column(Text, default="{}")
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


def make_engine_for(db_path: str):
    from .db import make_engine
    return make_engine(db_path)
