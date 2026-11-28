"""Simulator kompetisi sintetis untuk Tilik; offline, tanpa jaringan.

Menjalankan alur nyata pada DB sementara: Saring -> Tilik -> prioritas ->
cadangan -> klaim/kirim manual -> impor resmi. Semua kandidat ditandai
simulasi dan tidak pernah menyentuh profil investigasi/kompetisi.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, select

from . import tilik, tilik_official
from .config import Settings
from .db import make_engine, new_session_factory
from .models import (Base, Candidate, Evidence, Investigation, Report, ReportItem,
                     Review, RiskScore, ScanResult, Source, TilikRecord,
                     TilikSubmissionEvent, User, utcnow)
from .rekam import enable_append_only
from .sources import import_urls
from .urls import dedupe_key

TEKS = [
    "situs judi online bonus deposit harian tanpa batas",
    "pinjaman online ilegal bunga tinggi penagihan ancaman",
    "phishing login bank meminta kata sandi dan otp",
    "toko elektronik resmi dengan garansi dan alamat kantor",
    "layanan cloud legal dengan kontrak dan faktur pajak",
]
KATA = [f"token{i:03d}" for i in range(240)]


def _add_evidence(db, cand: Candidate, text: str) -> None:
    now = utcnow()
    db.add(Investigation(candidate_id=cand.id, pipeline_version=1,
                         started_at=now - timedelta(seconds=45), finished_at=now))
    db.add(Evidence(candidate_id=cand.id, jenis="teks", judul="simulasi",
                    konten_text=text,
                    hash_sha256=hashlib.sha256(text.encode()).hexdigest(),
                    sumber=cand.url_normatif, lengkap=True, pipeline_version=1))


def run(n: int = 120, seed: int = 7, workdir: str | None = None) -> dict:
    n = max(20, min(2000, int(n)))
    rng = random.Random(seed)
    started = time.perf_counter()
    tmp = tempfile.TemporaryDirectory(prefix="tilik-sim-") if workdir is None else None
    base = Path(workdir or tmp.name)
    base.mkdir(parents=True, exist_ok=True)
    settings = Settings(_env_file=None, data_dir=str(base / "data"), profile="simulasi")
    if workdir is not None:
        existing = sorted(Path(settings.data_dir).glob("sibertrace_*.db"))
        if existing:
            raise FileExistsError(
                f"menolak menulis DB yang sudah ada: {existing[0]}")
    engine = make_engine(str(settings.db_path))
    enable_append_only(engine)
    Base.metadata.create_all(engine)
    factory = new_session_factory(engine)
    db = factory()
    try:
        source = Source(slug="simulasi", nama="Simulator", jenis="fixture",
                        ketentuan="sintetis", tanggal_periksa_ketentuan=utcnow(),
                        kuota_harian=10**9, enabled=True)
        admin = User("sim_admin", "Simulasi!123", "admin")
        operator = User("sim_operator", "Simulasi!123", "operator")
        reviewer = User("sim_reviewer", "Simulasi!123", "reviewer")
        db.add_all([source, admin, operator, reviewer])
        db.commit()

        urls: list[tuple[str, str]] = []
        text_by_url: dict[str, str] = {}
        for i in range(n):
            host = f"situs-{i:04d}.example"
            if i % 3 == 0:
                teks = TEKS[(i // 3) % len(TEKS)]
            else:
                teks = "konten unik " + " ".join(rng.choice(KATA) for _ in range(80))
            url = f"https://{host}/halaman"
            urls.append((url, teks))
            text_by_url[url] = teks
            # Duplikat URL/normalisasi harus ditolak Saring dan tidak masuk Tilik.
            if i % 5 == 0:
                duplikat = f"https://{host}/halaman?utm_source=duplikat"
                urls.append((duplikat, teks))
                text_by_url[duplikat] = teks
            if i % 7 == 0:
                duplikat = f"https://{host}/halaman/"
                urls.append((duplikat, teks))
                text_by_url[duplikat] = teks
        impor = import_urls(db, [u for u, _ in urls], source_id=source.id,
                            simulasi=True, profile="simulasi", user_id=admin.id)
        accepted = [row["candidate_id"] for row in impor["hasil"]
                    if row["status"] == "dibuat"]
        rejected = impor["ringkasan"]["duplikat"]

        candidates = db.scalars(select(Candidate).order_by(Candidate.id)).all()
        for cand in candidates:
            text = text_by_url.get(cand.url_asli, "konten sintetis")
            if cand.scans:
                continue
            cand.title_hash = hashlib.sha256(text.encode()).hexdigest()[:16]
            db.add(ScanResult(candidate_id=cand.id, stage="sisir",
                              data=json.dumps({"judul": text, "teks": text})))
            db.add(RiskScore(candidate_id=cand.id, total=rng.randint(20, 95),
                             kategori="judol" if "judi" in text else "netral"))
            tilik.ensure_record(db, cand)
        db.commit()

        verdicts: dict[str, int] = {}
        for cand in candidates[:200]:
            hasil = tilik.check_duplicates(db, cand)
            verdicts[hasil["verdict"]] = verdicts.get(hasil["verdict"], 0) + 1
        db.commit()

        records = db.scalars(select(TilikRecord).order_by(TilikRecord.id)).all()
        for rec in records:
            cand = db.get(Candidate, rec.candidate_id)
            tilik.refresh_priority(db, rec, cand)
            if cand.status == "kandidat_baru":
                cand.status = "disetujui_dilaporkan"
                rec.status_investigasi = "siap_dikirim"
                rec.status_review = "disetujui"
                now = utcnow()
                db.add(Review(candidate_id=cand.id, user_id=reviewer.id,
                              dari_status="sedang_dianalisis",
                              ke_status="menunggu_validasi_manusia",
                              alasan="simulasi review", created_at=now - timedelta(seconds=60)))
                db.add(Review(candidate_id=cand.id, user_id=reviewer.id,
                              dari_status="menunggu_validasi_manusia",
                              ke_status="disetujui_dilaporkan",
                              alasan="simulasi setuju", created_at=now - timedelta(seconds=30)))
                _add_evidence(db, cand, f"bukti {cand.id}")
        db.commit()

        # Sebagian disimpan sebagai cadangan; pengambilannya lewat integritas bukti.
        for rec in records[::7]:
            rec.status_investigasi = "kandidat_cadangan"
            rec.status_pengiriman = "belum_dikirim"
        db.commit()
        cadangan_diambil = 0
        for _ in range(min(5, len(records))):
            try:
                tilik.take_backup(db, operator.id, data_dir=settings.data_dir,
                                  profile=settings.profile)
                cadangan_diambil += 1
            except tilik.TilikError:
                break
        db.commit()

        siap = [rec for rec in db.scalars(select(TilikRecord)).all()
                if rec.status_investigasi == "siap_dikirim"
                and rec.status_pengiriman == "belum_dikirim"]
        terkirim = 0
        kirim_ganda_ditolak = 0
        for rec in siap[:max(1, len(siap) // 3)]:
            try:
                tilik.claim_submission(db, rec, operator.id, profile=settings.profile)
                tilik.record_submission(db, rec, operator.id,
                                        f"sim-{seed}-{rec.id:06d}", "terkirim",
                                        catatan="simulasi", profile=settings.profile)
                terkirim += 1
            except tilik.TilikError:
                db.rollback()
        db.commit()

        # Impor hasil resmi sintetis untuk sebagian rekaman terkirim.
        known_ids = [rec.candidate_id for rec in db.scalars(
            select(TilikRecord).where(TilikRecord.status_pengiriman == "dikirim_manual")
        ).all()][:10]
        rows = []
        for cid in known_ids:
            cand = db.get(Candidate, cid)
            rows.append({"url": cand.url_normatif, "status_resmi": "valid",
                         "status_duplikasi": "tidak_duplikat",
                         "sumber": "panitia-simulasi",
                         "external_ref": f"sim-{seed}-{cid}"})
        official = {"diimpor": 0, "tidak_ditemukan": [], "idempoten": []}
        if rows:
            parsed = [tilik_official._row(row, "panitia-simulasi", "json") for row in rows]
            official = tilik_official.import_rows(db, settings, parsed, operator.id)
            db.commit()

        # Kirim ganda harus ditolak oleh status/constraint, bukan dicegah UI saja.
        for rec in db.scalars(select(TilikRecord).where(
                TilikRecord.status_pengiriman == "dikirim_manual")).all()[:5]:
            try:
                tilik.claim_submission(db, rec, operator.id, profile=settings.profile)
            except tilik.TilikConflict:
                kirim_ganda_ditolak += 1

        ringkas = tilik.pantau_ringkasan(db)
        total = len(records)
        return {
            "simulasi": True,
            "profil": settings.profile,
            "jumlah_diminta": n,
            "url_diumpankan": len(urls),
            "kandidat_diterima": len(accepted),
            "ditolak_saring": rejected,
            "verdict_internal": verdicts,
            "cadangan_diambil": cadangan_diambil,
            "terkirim_manual": terkirim,
            "kirim_ganda_ditolak": kirim_ganda_ditolak,
            "hasil_resmi_diimpor": official.get("diimpor", 0),
            "total_tilik": total,
            "ringkasan": ringkas,
            "detik": round(time.perf_counter() - started, 3),
            "catatan": ("Simulasi offline. Deduplikasi internal bukan putusan panitia; "
                        "poin resmi tidak diprediksi."),
        }
    finally:
        db.close()
        engine.dispose()
        if tmp is not None:
            tmp.cleanup()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulator Tilik offline")
    parser.add_argument("--n", type=int, default=120, help="jumlah kandidat dasar")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--workdir", default=None,
                        help="direktori kerja; default sementara dan dihapus")
    args = parser.parse_args(argv)
    print(json.dumps(run(args.n, args.seed, args.workdir),
                     ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())