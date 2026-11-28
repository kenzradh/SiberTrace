"""Benchmark skala impor + API pada 100/1k/10k/100k kandidat.

Setiap ukuran dijalankan di proses dan DB baru agar RAM terisolasi.
Jalankan: python -m sibertrace.bench_scale
Hasil JSON: durasi impor, impor ulang (dedupe), latensi API, ukuran DB, RSS peak.
"""
from __future__ import annotations

import json
import os
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

SIZES = (100, 1_000, 10_000, 100_000)
BATCH = 1_000


def _urls(count: int) -> list[str]:
    return [f"https://skala-{i % 1000}.example/berkas-{i}" for i in range(count)]


def _fresh(settings):
    from alembic import command

    from .app import _alembic_cfg
    from .db import make_engine, new_session_factory
    from .rekam import enable_append_only
    from .seed import seed

    engine = make_engine(str(settings.db_path))
    enable_append_only(engine)
    command.upgrade(_alembic_cfg(settings), "head")
    db = new_session_factory(engine)()
    seed(db, settings, run_pipeline=False)
    return engine, db


def _import_batches(db, urls: list[str], harapan: str) -> float:
    from .sources import import_urls

    started = time.perf_counter()
    for start in range(0, len(urls), BATCH):
        chunk = urls[start:start + BATCH]
        result = import_urls(db, chunk, simulasi=True)
        if result["ringkasan"][harapan] != len(chunk):
            raise SystemExit(f"impor gagal pada batch {start}: {result['ringkasan']}")
    return time.perf_counter() - started


def _api_ms(data_dir: str) -> dict:
    from fastapi.testclient import TestClient

    from .app import create_app
    from .config import Settings

    settings = Settings(_env_file=None, data_dir=data_dir, profile="simulasi",
                        rate_limit_per_min=100_000)
    with TestClient(create_app(settings)) as client:
        password = settings.credentials_path.read_text().splitlines()[1].split()[1]
        login = client.post("/api/auth/login", headers={"Origin": "http://testserver"},
                            json={"username": "admin", "password": password})
        login.raise_for_status()
        result = {}
        for label, path in (("kendali_summary", "/api/kendali/summary"),
                            ("kandidat_page", "/api/jelajah/candidates?per_page=50")):
            client.get(path)
            timings = []
            for _ in range(5):
                started = time.perf_counter()
                response = client.get(path)
                response.raise_for_status()
                timings.append((time.perf_counter() - started) * 1000)
            result[label] = round(statistics.median(timings), 1)
        return result


def run_size(count: int, root: str) -> dict:
    from .config import Settings

    data_dir = os.path.join(root, f"skala-{count}")
    shutil.rmtree(data_dir, ignore_errors=True)
    os.makedirs(data_dir)
    settings = Settings(_env_file=None, data_dir=data_dir, profile="simulasi",
                        rate_limit_per_min=100_000)
    engine, db = _fresh(settings)
    urls = _urls(count)
    hasil = {"kandidat": count}
    try:
        hasil["impor_s"] = round(_import_batches(db, urls, "dibuat"), 2)
        hasil["impor_ulang_s"] = round(_import_batches(db, urls, "duplikat"), 2)
    finally:
        db.close()
        engine.dispose()
    hasil["db_mb"] = round(settings.db_path.stat().st_size / 1024 / 1024, 2)
    hasil["rss_peak_mb"] = round(
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    hasil.update(_api_ms(data_dir))
    return hasil


def main() -> None:
    if os.environ.get("SIBERTRACE_BENCH_CHILD"):
        count = int(os.environ["SIBERTRACE_BENCH_CHILD"])
        print(json.dumps(run_size(count, os.environ["SIBERTRACE_BENCH_DIR"])))
        return
    root = tempfile.mkdtemp(prefix="sibertrace-skala-")
    results = []
    try:
        for count in SIZES:
            env = dict(os.environ, SIBERTRACE_BENCH_CHILD=str(count),
                       SIBERTRACE_BENCH_DIR=root)
            child = subprocess.run([sys.executable, "-m", "sibertrace.bench_scale"],
                                   env=env, check=True, capture_output=True, text=True)
            results.append(json.loads(child.stdout.strip().splitlines()[-1]))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
