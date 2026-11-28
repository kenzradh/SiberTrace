"""Seeder: akun awal, sumber, provider AI, pengaturan, dataset simulasi.

Hanya dijalankan saat basis data kosong. Kredensial dicatat di
<data_dir>/credentials.txt (mode 0600) — hapus/rotasi setelah dipakai.
"""
from __future__ import annotations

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


def seed(db, settings: Settings, run_pipeline: bool = True) -> dict:
    if db.scalar(select(User.id).limit(1)) is not None:
        return {"status": "sudah_diisi"}

    # 1) Akun awal (password acak; dicatat di credentials.txt)
    cred = {}
    for username, role in [("admin", "admin"), ("analis_a", "analyst"),
                           ("pemeriksa", "reviewer"), ("operator", "operator")]:
        pw = os.environ.get("SIBERTRACE_PASSWORD_" + username.upper()) \
            or f"{username.title()}-{secrets.token_hex(5)}"
        cred[username] = pw
        db.add(User(username, pw, role))

    # 2) Sumber data
    db.add(Source(slug="manual", nama="Input manual", jenis="manual",
                  ketentuan="Input pengguna; tidak ada pihak ketiga.",
                  tanggal_periksa_ketentuan=utcnow(), kuota_harian=10000, enabled=True))
    db.add(Source(slug="file", nama="Impor file (CSV/TXT/JSON)", jenis="file",
                  ketentuan="File milik pengguna; pastikan sumber data di dalamnya sah.",
                  tanggal_periksa_ketentuan=utcnow(), kuota_harian=5000, enabled=True))
    db.add(Source(slug="fixture", nama="Dataset sintetis (simulasi)", jenis="fixture",
                  ketentuan="Data sintetis untuk pengembangan & pengujian; BUKAN data investigasi nyata.",
                  tanggal_periksa_ketentuan=utcnow(), kuota_harian=1000, enabled=True))

    # 3) Provider AI
    db.add(AIProvider(slug="echo", nama="Echo (offline)", tipe="offline",
                      model="echo-rules",
                      enabled=(settings.ai_default_provider == "echo"),
                      available=True,
                      catatan="Meniru keluaran AI dari aturan; untuk uji integrasi."))
    db.add(AIProvider(slug="ollama", nama="Ollama (lokal)", tipe="lokal",
                      endpoint=settings.ollama_url, model=settings.ollama_model,
                      enabled=False, available=True,
                      catatan="Aktifkan bila Ollama berjalan dan RAM cukup (>=8 GB)."))
    db.add(AIProvider(slug="deepseek", nama="DeepSeek (API)", tipe="api",
                      endpoint=settings.deepseek_base_url, model=settings.deepseek_model,
                      enabled=False, available=bool(os.environ.get("DEEPSEEK_API_KEY")),
                      catatan="Biaya API; batasi dengan kuota token harian."))
    db.add(AIProvider(slug="netra", nama="Netra Runtime", tipe="api", model="netra",
                      enabled=False, available=False,
                      catatan="BELUM DIVERIFIKASI: endpoint & skema keluaran belum dikonfirmasi."))

    # 4) Pengaturan
    _set(db, "mode", "simulasi")
    _set(db, "network_kill_switch", "false")
    _set(db, "pipeline.concurrency", str(settings.pipeline_concurrency))
    _set(db, "pipeline.max_attempts", str(settings.pipeline_max_attempts))
    _set(db, "ai.provider", settings.ai_default_provider)
    _set(db, "jadwal.kompetisi",
         '{"start_submit": "2026-12-05T00:00+07:00", "end_submit": "2026-12-06T00:00+07:00", '
         '"diverifikasi": "2026-11-28", "sumber": "https://imphnen.dev/hackaton-anti-judol/jadwal"}')
    audit_fn(db, "seed", "inisialisasi", subjek="system",
             detail={"akun": list(cred), "admin_password_dari_env":
                     bool(os.environ.get("SIBERTRACE_PASSWORD_ADMIN"))})
    db.commit()

    cred_file = settings.evidence_dir.parent / "credentials.txt"
    cred_file.write_text(
        "Kredensial SiberTrace (lokal). Rotasi setelah produksi digunakan.\n"
        + "\n".join(f"{u}  {pw}" for u, pw in cred.items()) + "\n",
        encoding="utf-8")
    os.chmod(cred_file, 0o600)

    # 5) Dataset simulasi: impor semua fixture + jalankan pipeline
    sites = load_fixtures(settings.fixtures_path)
    src = db.scalar(select(Source).where(Source.slug == "fixture"))
    import_urls(db, [s["url"] for s in sites], source_id=src.id, simulasi=True)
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
    return {"status": "diisi", "candidates": n}
