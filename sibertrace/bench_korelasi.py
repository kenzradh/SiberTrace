"""Benchmark terpisah untuk deduplikasi Tilik dan korelasi Lacak.

Ukuran: 100, 1.000, 10.000, 100.000 kandidat. Setiap ukuran berjalan di proses
dan DB baru agar RAM terisolasi. Dedupe dan korelasi diukur terpisah.

Jalankan: python -m sibertrace.bench_korelasi
"""
from __future__ import annotations

import hashlib
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time

SIZES = (100, 1_000, 10_000, 100_000)
BATCH = 1_000
BLOCKED_RATIO = 0.01


def _fp(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def _seed_rows(db, count: int) -> None:
    from .models import Candidate, TilikOfficialCheck, TilikRecord

    blocked = max(1, count // 100)
    candidates: list[Candidate] = []
    records: list[TilikRecord] = []
    blocked_fp: list[str] = []
    blocked_title: list[str] = []
    for i in range(count):
        host = f"bench-{i:06d}.example"
        fingerprint = _fp(f"konten-{i}")
        title = _fp(f"judul-{i}")
        cand = Candidate(
            url_asli=f"https://{host}/", url_normatif=f"https://{host}/",
            host=host, path="/", dedupe_key=f"bench:{i}", simulasi=True,
            status="kandidat_baru", title_hash=title,
        )
        candidates.append(cand)
        records.append(TilikRecord(candidate_id=0, dedupe_key=f"bench:{i}",
                                   content_fingerprint=fingerprint))
        if i < blocked:
            blocked_fp.append(fingerprint)
            blocked_title.append(title)
    db.add_all(candidates)
    db.flush()
    for rec, cand in zip(records, candidates):
        rec.candidate_id = cand.id
    db.add_all(records)
    db.flush()
    # Beberapa kandidat baru sengaja mencerminkan konten/judul yang diblokir.
    for i in range(min(50, count - blocked)):
        records[blocked + i].content_fingerprint = blocked_fp[i % len(blocked_fp)]
        candidates[blocked + i].title_hash = blocked_title[i % len(blocked_title)]
    checks = [
        TilikOfficialCheck(candidate_id=candidates[i].id,
                           url=candidates[i].url_asli,
                           status_verifikasi_resmi="ditolak",
                           status_duplikasi_global="tidak_duplikat",
                           sumber="bench", external_ref=f"bench:{i}")
        for i in range(blocked)
    ]
    db.add_all(checks)
    db.commit()


def _run(count: int, root: str) -> dict:
    from . import lacak, tilik
    from .config import Settings
    from .db import Base, make_engine, new_session_factory

    data_dir = os.path.join(root, f"korelasi-{count}")
    shutil.rmtree(data_dir, ignore_errors=True)
    os.makedirs(data_dir)
    settings = Settings(_env_file=None, data_dir=data_dir, profile="simulasi",
                        rate_limit_per_min=100_000)
    engine = make_engine(str(settings.db_path))
    Base.metadata.create_all(engine)
    db = new_session_factory(engine)()
    try:
        started = time.perf_counter()
        _seed_rows(db, count)
        seed_s = time.perf_counter() - started
        from .models import Candidate
        from sqlalchemy import select
        target = db.scalar(select(Candidate).order_by(Candidate.id.desc()).limit(1))

        started = time.perf_counter()
        dedupe = tilik.check_duplicates(db, target)
        dedupe_s = time.perf_counter() - started

        started = time.perf_counter()
        korelasi = lacak.analyze(db, persist=False)
        korelasi_s = time.perf_counter() - started
        db.rollback()
        return {
            "kandidat": count,
            "seed_s": round(seed_s, 2),
            "dedupe_s": round(dedupe_s, 3),
            "korelasi_s": round(korelasi_s, 3),
            "dedupe_verdict": dedupe["verdict"],
            "pasangan": korelasi["pasangan"],
            "rss_peak_mb": round(
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
            "db_mb": round(settings.db_path.stat().st_size / 1024 / 1024, 2),
        }
    finally:
        db.close()
        engine.dispose()


def main() -> None:
    if os.environ.get("SIBERTRACE_KORELASI_CHILD"):
        count = int(os.environ["SIBERTRACE_KORELASI_CHILD"])
        print(json.dumps(_run(count, os.environ["SIBERTRACE_KORELASI_DIR"])))
        return
    sizes = SIZES
    if "--sizes" in sys.argv:
        sizes = tuple(int(x) for x in sys.argv[sys.argv.index("--sizes") + 1].split(","))
    root = tempfile.mkdtemp(prefix="sibertrace-korelasi-")
    results = []
    try:
        for count in sizes:
            env = dict(os.environ, SIBERTRACE_KORELASI_CHILD=str(count),
                       SIBERTRACE_KORELASI_DIR=root)
            child = subprocess.run([sys.executable, "-m", "sibertrace.bench_korelasi"],
                                   env=env, check=True, capture_output=True, text=True)
            results.append(json.loads(child.stdout.strip().splitlines()[-1]))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
