"""Seeder: akun awal, sumber, provider AI, pengaturan, dataset simulasi.

Fail-closed: seluruh izin jaringan/sumber dan verifikasi aturan kompetisi
dimulai TERKUNCI. Dataset sintetis hanya diimpor pada profil `simulasi`.
"""
from __future__ import annotations

import json
import os
import secrets

from sqlalchemy import func, select

from .config import Settings
from .models import AIProvider, Candidate, Source, SystemSetting, User, utcnow
from .rekam import audit as audit_fn
from .sources import import_urls, load_fixtures


def _set(db, key: str, value: str):
    row = db.get(SystemSetting, key)
    if row is None:
        db.add(SystemSetting(key=key, value=value))
    else:
        row.value = value


def _json(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False)


def seed(db, settings: Settings, run_pipeline: bool = True) -> dict:
    if db.scalar(select(User.id).limit(1)) is not None:
        return {"status": "sudah_diisi"}

    profile = settings.profile
    cred = {}
    for username, role in [("admin", "admin"), ("analis_a", "analyst"),
                           ("pemeriksa", "reviewer"), ("operator", "operator")]:
        pw = os.environ.get("SIBERTRACE_PASSWORD_" + username.upper()) \
            or f"{username.title()}-{secrets.token_hex(5)}"
        cred[username] = pw
        db.add(User(username, pw, role))

    db.add(Source(slug="manual", nama="Input manual", jenis="manual",
                  ketentuan="Input pengguna; tidak ada pihak ketiga.",
                  tanggal_periksa_ketentuan=utcnow(), kuota_harian=10000, enabled=True))
    db.add(Source(slug="file", nama="Impor file (CSV/TXT/JSON)", jenis="file",
                  ketentuan="File milik pengguna; pastikan sumber data di dalamnya sah.",
                  tanggal_periksa_ketentuan=utcnow(), kuota_harian=5000, enabled=True))
    db.add(Source(slug="fixture", nama="Dataset sintetis (simulasi)", jenis="fixture",
                  ketentuan="Data sintetis untuk pengembangan & pengujian; BUKAN data investigasi nyata.",
                  tanggal_periksa_ketentuan=utcnow(), kuota_harian=1000,
                  enabled=(profile == "simulasi")))
    db.add(Source(slug="rintis_fixture", nama="Rintis fixture domain",
                  jenis="fixture",
                  ketentuan="Data domain sintetis; bukan registri nyata.",
                  tanggal_periksa_ketentuan=utcnow(), kuota_harian=1000,
                  enabled=(profile == "simulasi")))
    db.add(Source(slug="rintis_public", nama="Rintis mirror publik",
                  jenis="mirror",
                  ketentuan="Terkunci sampai lisensi dan izin sumber diverifikasi.",
                  tanggal_periksa_ketentuan=None, kuota_harian=500,
                  enabled=False))

    db.add(AIProvider(slug="echo", nama="Echo (offline)", tipe="offline",
                      koneksi="offline", auth_mode="none",
                      model="echo-rules", enabled=False, available=True,
                      catatan="Meniru keluaran AI dari aturan; untuk uji integrasi."))
    db.add(AIProvider(slug="ollama", nama="Ollama (lokal)", tipe="lokal",
                      koneksi="lokal", auth_mode="none",
                      endpoint=settings.ollama_url, model=settings.ollama_model,
                      enabled=False, available=True,
                      catatan="Aktifkan bila Ollama berjalan dan RAM cukup (>=8 GB)."))
    db.add(AIProvider(slug="deepseek", nama="DeepSeek (API)", tipe="api",
                      koneksi="openai", auth_mode="env",
                      api_key_env=settings.deepseek_api_key_env,
                      endpoint=settings.deepseek_base_url, model=settings.deepseek_model,
                      enabled=False, available=bool(os.environ.get("DEEPSEEK_API_KEY")),
                      catatan="Biaya API; dibatasi anggaran token harian."))
    db.add(AIProvider(slug="netra", nama="Netra Runtime", tipe="api",
                      koneksi="openai", auth_mode="env", api_key_env="NETRA_API_KEY",
                      model="netra", enabled=False, available=False,
                      catatan="BELUM DIVERIFIKASI: endpoint & skema keluaran belum dikonfirmasi."))

    _set(db, "mode", "simulasi")
    _set(db, "profile", profile)
    _set(db, "network_kill_switch", "true")  # fail-closed saat inisialisasi
    _set(db, "pipeline.concurrency", str(settings.pipeline_concurrency))
    _set(db, "pipeline.max_attempts", str(settings.pipeline_max_attempts))
    _set(db, "ai.provider", "none")
    _set(db, "ai.model", "")
    _set(db, "ai.egress_test", "false")
    _set(db, "tilik.weights", _json({
        "risk": 0.30, "evidence": 0.20, "freshness": 0.10,
        "relationship": 0.10, "review": 0.15, "official": 0.10,
        "duplicate_risk": 0.05}))
    _set(db, "tilik.official_api", _json({
        "enabled": False, "url": "", "sumber": "", "timeout_s": 10,
        "catatan": "API resmi hanya dipakai bila dikonfigurasi dan diizinkan eksplisit."}))
    _set(db, "rintis.sumber", _json({
        "fixture_domain": {"allowed": True, "verified": True,
                           "license": "sintetis",
                           "catatan": "fixture lokal; bukan registri nyata"},
        "public_mirror": {"allowed": False, "verified": False,
                          "license": "",
                          "catatan": "terkunci sampai lisensi/ketentuan diverifikasi"}}))
    _set(db, "pantau.jadwal", _json({
        "interval_hours": 24, "mode_default": "simulasi",
        "catatan": "mode simulasi default; pemeriksaan nyata butuh izin sumber/jaringan"}))
    _set(db, "operasi.batas", _json({
        "max_kandidat_per_siklus": 50, "max_rintis_per_siklus": 100,
        "max_analisis_lacak": 200, "max_pemeriksaan_pantau": 50}))
    _set(db, "izin.tilik_api", _json({
        "allowed": False, "allowed_by": None, "allowed_at": None,
        "catatan": "terkunci default; bukan akses ke akun peserta lain"}))
    # Persyaratan terpisah, semuanya terkunci.
    _set(db, "izin.jaringan", _json({"allowed": False, "allowed_by": None,
                                     "allowed_at": None, "catatan": "terkunci default"}))
    _set(db, "izin.sumber", _json({"allowed": False, "allowed_by": None,
                                   "allowed_at": None, "catatan": "terkunci default"}))
    _set(db, "verifikasi.aturan_kompetisi",
         _json({"verified": False, "verified_by": None, "verified_at": None,
                "sumber": "", "ringkasan": "belum diverifikasi"}))
    _set(db, "jadwal.kompetisi",
         _json({"start_submit": settings.comp_submit_start,
                "end_submit": settings.comp_submit_end,
                "catatan": "konfigurasi jadwal; bukan bukti verifikasi aturan"}))
    audit_fn(db, "seed", "inisialisasi", subjek="system",
             detail={"akun": list(cred), "profil": profile,
                     "admin_password_dari_env":
                         bool(os.environ.get("SIBERTRACE_PASSWORD_ADMIN"))})
    db.commit()

    cred_file = settings.credentials_path
    cred_file.write_text(
        "Kredensial SiberTrace (lokal, profil %s). Rotasi setelah produksi.\n" % profile
        + "\n".join(f"{u}  {pw}" for u, pw in cred.items()) + "\n",
        encoding="utf-8")
    os.chmod(cred_file, 0o600)

    # Dataset simulasi HANYA pada profil simulasi.
    if profile == "simulasi":
        sites = load_fixtures(settings.fixtures_path)
        src = db.scalar(select(Source).where(Source.slug == "fixture"))
        import_urls(db, [s["url"] for s in sites], source_id=src.id,
                    simulasi=True, profile=profile)
        if run_pipeline:
            from .pipeline import process_jobs_once, start_pipeline
            ids = [i for i in db.scalars(select(Candidate.id)).all()]
            start_pipeline(db, ids)
            guard = 0
            while guard < 500:
                if process_jobs_once(db, settings, limit=50) == 0:
                    break
                guard += 1
    db.commit()
    n = db.scalar(select(func.count(Candidate.id)))
    return {"status": "diisi", "candidates": n, "profile": profile}
