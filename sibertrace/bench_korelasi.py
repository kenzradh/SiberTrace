"""Benchmark terpisah untuk deduplikasi Tilik dan korelasi Lacak.

Ukuran: 100, 1.000, 10.000, 100.000 kandidat. `legacy` mempertahankan metode
historis (seed+dedupe+korelasi dalam satu proses); fase terpisah menggunakan DB identik.

Jalankan ringan: python -m sibertrace.bench_korelasi --sizes 100,1000
Jalankan penuh: python -m sibertrace.bench_korelasi --sizes 100,1000,10000,100000
Rasio fingerprint kosong: python -m sibertrace.bench_korelasi --sizes 100 --empty-ratios 0,0.25,0.5,0.75,1
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager

SIZES = (100, 1_000, 10_000, 100_000)
BATCH = 1_000
BLOCKED_RATIO = 0.01
LOCK_PATH = "/tmp/opencode/sibertrace-benchmark.lock"
_VOLATILE_OUTPUT_KEYS = {"checked_at", "created_at", "updated_at", "diperiksa_at"}


@contextmanager
def _benchmark_lock():
    import fcntl

    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    fd = os.open(LOCK_PATH, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+", encoding="ascii") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"benchmark resource lock busy: {LOCK_PATH}") from exc
        lock.seek(0)
        lock.truncate()
        command = " ".join(sys.argv).replace("\n", " ")[:512]
        lock.write(f"pid={os.getpid()}\nowner=agent-02\n"
                   f"started_at={time.time():.6f}\ncommand={command}\n")
        lock.flush()
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile, matching common latency reporting convention."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(len(ordered) * q) - 1))]


def _canonical_output(value):
    """Canonicalize result JSON while excluding timestamps only."""
    if isinstance(value, dict):
        return {key: _canonical_output(item) for key, item in sorted(value.items())
                if key not in _VOLATILE_OUTPUT_KEYS}
    if isinstance(value, list):
        return [_canonical_output(item) for item in value]
    return value


def _output_digest(value) -> str:
    payload = json.dumps(_canonical_output(value), sort_keys=True,
                         ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


@contextmanager
def _query_phase(state: dict, name: str):
    previous = state.get("phase")
    state["phase"] = name
    try:
        yield
    finally:
        state["phase"] = previous


def _empty_fingerprint_indices(count: int, ratio: float) -> set[int]:
    if not 0.0 <= ratio <= 1.0:
        raise ValueError("fingerprint-empty ratio must be between 0 and 1")
    target = round(count * ratio)
    return set(range(target))


def _rss_kib(status: str) -> int | None:
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            try:
                return int(line.split()[1])
            except (IndexError, ValueError):
                return None
    return None


def _proc_io(pid: int) -> dict[str, int] | None:
    try:
        values = {}
        for line in open(f"/proc/{pid}/io", encoding="ascii"):
            key, value = line.split(":", 1)
            if key in ("read_bytes", "write_bytes"):
                values[key] = int(value)
        return values
    except (OSError, ValueError):
        return None


def _proc_memory(pid: int) -> dict:
    """Best-effort Linux process-tree RSS/PSS snapshot; no dependency required."""
    proc = "/proc"
    try:
        children: dict[int, list[int]] = {}
        for name in os.listdir(proc):
            if not name.isdigit():
                continue
            try:
                raw = open(f"{proc}/{name}/stat", encoding="ascii").read()
                fields = raw[raw.rfind(")") + 2:].split()
                children.setdefault(int(fields[1]), []).append(int(name))
            except (OSError, ValueError, IndexError):
                continue
        todo, seen = [pid], set()
        while todo:
            current = todo.pop()
            if current in seen:
                continue
            seen.add(current)
            todo.extend(children.get(current, ()))
        rss = pss = 0
        rss_available = False
        pss_available = True
        pss_seen = False
        for current in seen:
            try:
                status = open(f"{proc}/{current}/status", encoding="ascii").read()
            except OSError:
                continue
            value = _rss_kib(status)
            if value is not None:
                rss += value
                rss_available = True
            try:
                smaps = open(f"{proc}/{current}/smaps_rollup", encoding="ascii").read()
                pss += next(int(line.split()[1]) for line in smaps.splitlines()
                            if line.startswith("Pss:"))
                pss_seen = True
            except (OSError, StopIteration, ValueError):
                pss_available = False
        return {"process_tree_rss_kib": rss if rss_available else None,
                "process_tree_pss_kib": pss if pss_available and pss_seen else None,
                "process_count": len(seen)}
    except OSError:
        return {"process_tree_rss_kib": None, "process_tree_pss_kib": None,
                "process_count": None}


def _sample_process_tree(pid: int, stop: threading.Event, sample: dict) -> None:
    interval = float(os.environ.get("SIBERTRACE_KORELASI_SAMPLE_INTERVAL_S", "0.05"))
    if interval <= 0:
        raise ValueError("sample interval must be positive")
    sample["interval_s"] = interval
    while not stop.wait(interval):
        state = _proc_memory(pid)
        if state["process_tree_rss_kib"] is not None:
            sample["rss_kib"] = max(sample.get("rss_kib", 0), state["process_tree_rss_kib"])
        if state["process_tree_pss_kib"] is not None:
            sample["pss_kib"] = max(sample.get("pss_kib", 0), state["process_tree_pss_kib"])


def _fp(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def _dataset_signature(db) -> str:
    from .models import Candidate, ScanResult, TilikOfficialCheck, TilikRecord
    from sqlalchemy import select

    digest = hashlib.sha256()
    rows = select(
        Candidate.id, Candidate.url_asli, Candidate.url_normatif, Candidate.host,
        Candidate.path, Candidate.dedupe_key, Candidate.title_hash,
        TilikRecord.dedupe_key, TilikRecord.content_fingerprint,
    ).join(TilikRecord, TilikRecord.candidate_id == Candidate.id).order_by(Candidate.id)
    for row in db.execute(rows):
        digest.update("\x1f".join("" if value is None else str(value) for value in row).encode())
        digest.update(b"\n")
    for row in db.execute(select(ScanResult.candidate_id, ScanResult.stage, ScanResult.data)
                          .order_by(ScanResult.candidate_id, ScanResult.id)):
        digest.update("\x1f".join("" if value is None else str(value) for value in row).encode())
        digest.update(b"\n")
    for row in db.execute(select(TilikOfficialCheck.candidate_id,
                                 TilikOfficialCheck.status_verifikasi_resmi,
                                 TilikOfficialCheck.status_duplikasi_global,
                                 TilikOfficialCheck.external_ref)
                          .order_by(TilikOfficialCheck.candidate_id,
                                    TilikOfficialCheck.id)):
        digest.update("\x1f".join("" if value is None else str(value) for value in row).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def _dedupe_snapshot(db) -> list[dict]:
    from .models import Candidate, TilikRecord
    from sqlalchemy import select

    rows = db.execute(select(
        Candidate.id, Candidate.url_normatif, TilikRecord.status_duplikasi_internal,
        TilikRecord.status_duplikasi_global, TilikRecord.status_verifikasi_resmi,
        TilikRecord.risk_score, TilikRecord.duplicate_risk_score,
        TilikRecord.priority_score, TilikRecord.content_fingerprint,
    ).join(TilikRecord, TilikRecord.candidate_id == Candidate.id)
        .order_by(Candidate.id)).all()
    return [{
        "candidate_id": row[0], "url": row[1],
        "status_duplikasi_internal": row[2],
        "status_duplikasi_global": row[3],
        "status_verifikasi_resmi": row[4],
        "risk_score": row[5], "duplicate_risk_score": row[6],
        "priority_score": row[7], "content_fingerprint": row[8],
    } for row in rows]


def _full_dedupe_output(db, tilik) -> list[dict]:
    from .models import Candidate
    from sqlalchemy import select

    return [tilik.check_duplicates(db, candidate)
            for candidate in db.scalars(select(Candidate).order_by(Candidate.id)).all()]


def _seed_rows_legacy(db, count: int, empty_ratio: float = 0.0) -> None:
    from .models import Candidate, ScanResult, TilikOfficialCheck, TilikRecord

    blocked = max(1, count // 100)
    candidates = []
    records = []
    blocked_fp = []
    blocked_title = []
    empty_indices = _empty_fingerprint_indices(count, empty_ratio)
    for i in range(count):
        host = f"bench-{i:06d}.example"
        fingerprint = _fp(f"konten-{i}")
        if i in empty_indices:
            fingerprint = ""
        title = _fp(f"judul-{i}")
        candidates.append(Candidate(
            url_asli=f"https://{host}/", url_normatif=f"https://{host}/",
            host=host, path="/", dedupe_key=f"bench:{i}", simulasi=True,
            status="kandidat_baru", title_hash=title))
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
    for i in range(min(50, count - blocked)):
        records[blocked + i].content_fingerprint = blocked_fp[i % len(blocked_fp)]
        candidates[blocked + i].title_hash = blocked_title[i % len(blocked_title)]
    db.add_all(TilikOfficialCheck(
        candidate_id=candidates[i].id, url=candidates[i].url_asli,
        status_verifikasi_resmi="ditolak", status_duplikasi_global="tidak_duplikat",
        sumber="bench", external_ref=f"bench:{i}") for i in range(blocked))
    db.add_all(ScanResult(
        candidate_id=candidates[i].id, stage="sisir",
        data=json.dumps({"judul": f"judul-{i}", "teks": f"konten-{i}"}))
        for i in sorted(empty_indices))
    db.commit()


def _seed_rows(db, count: int, empty_ratio: float = 0.0) -> None:
    from .models import Candidate, ScanResult, TilikOfficialCheck, TilikRecord

    blocked = max(1, count // 100)
    blocked_fp: list[str] = []
    blocked_title: list[str] = []
    empty_indices = _empty_fingerprint_indices(count, empty_ratio)
    for start in range(0, count, BATCH):
        end = min(count, start + BATCH)
        candidates = []
        fingerprints = []
        for i in range(start, end):
            host = f"bench-{i:06d}.example"
            fingerprint = _fp(f"konten-{i}")
            if i in empty_indices:
                fingerprint = ""
            title = _fp(f"judul-{i}")
            if i < blocked:
                blocked_fp.append(fingerprint)
                blocked_title.append(title)
            elif i < blocked + 50:
                fingerprint = blocked_fp[(i - blocked) % len(blocked_fp)]
                title = blocked_title[(i - blocked) % len(blocked_title)]
            candidates.append(Candidate(
                url_asli=f"https://{host}/", url_normatif=f"https://{host}/",
                host=host, path="/", dedupe_key=f"bench:{i}", simulasi=True,
                status="kandidat_baru", title_hash=title,
            ))
            fingerprints.append(fingerprint)
        db.add_all(candidates)
        db.flush()
        db.add_all(TilikRecord(candidate_id=cand.id, dedupe_key=f"bench:{i}",
                               content_fingerprint=fingerprint)
                   for i, (cand, fingerprint) in enumerate(
                       zip(candidates, fingerprints), start=start))
        if start < blocked:
            db.add_all(TilikOfficialCheck(
                candidate_id=candidates[i - start].id,
                url=f"https://bench-{i:06d}.example/",
                status_verifikasi_resmi="ditolak",
                status_duplikasi_global="tidak_duplikat",
                sumber="bench", external_ref=f"bench:{i}")
                for i in range(start, min(end, blocked)))
        db.add_all(ScanResult(
            candidate_id=candidates[i - start].id, stage="sisir",
            data=json.dumps({"judul": f"judul-{i}", "teks": f"konten-{i}"}))
            for i in sorted(empty_indices.intersection(range(start, end))))
        db.flush()
        db.commit()  # durability before releasing bounded ORM objects
        db.expunge_all()


def _run(count: int, root: str, phase: str = "legacy") -> dict:
    bootstrap_start = time.perf_counter()
    from . import lacak, tilik
    from .config import Settings
    from .db import Base, make_engine, new_session_factory

    data_dir = os.path.join(root, os.environ.get("SIBERTRACE_KORELASI_VARIANT", "baseline"))
    os.makedirs(data_dir, exist_ok=True)
    settings = Settings(_env_file=None, data_dir=data_dir, profile="simulasi",
                        rate_limit_per_min=100_000)
    engine = make_engine(str(settings.db_path))
    if phase in ("seed", "seed_batch", "legacy") or not settings.db_path.exists():
        Base.metadata.create_all(engine)
    db = new_session_factory(engine)()
    try:
        import tracemalloc
        from sqlalchemy import event
        query_state = {"phase": "startup", "phase_counts": {},
                       "operation_counts": {}, "total": 0}
        initial_rss = _rss_kib(open(f"/proc/{os.getpid()}/status").read())
        initial_io = _proc_io(os.getpid())
        sample_stop = threading.Event()
        sample = {}
        sampler = threading.Thread(target=_sample_process_tree,
                                   args=(os.getpid(), sample_stop, sample), daemon=True)
        sampler.start()
        def count_query(_conn, _cursor, _statement, _parameters, _context, _many):
            statement = _statement.lstrip().upper()
            phase_bucket = query_state["phase"] or "unattributed"
            bucket = None
            if "LACAK_EVIDENCE" in statement:
                bucket = "evidence_retrieval"
            elif statement.startswith(("INSERT", "UPDATE", "DELETE")):
                bucket = "persistence"
            phase_counts = query_state["phase_counts"]
            phase_counts[phase_bucket] = phase_counts.get(phase_bucket, 0) + 1
            if bucket is not None and bucket != phase_bucket:
                operation_counts = query_state["operation_counts"]
                operation_counts[bucket] = operation_counts.get(bucket, 0) + 1
            query_state["total"] += 1
        event.listen(engine, "before_cursor_execute", count_query)
        tracemalloc.start()
        started_wall = time.perf_counter()
        started_cpu = time.process_time()
        result = {}
        empty_ratio = float(os.environ.get("SIBERTRACE_KORELASI_EMPTY_RATIO", "0"))
        if phase in ("seed", "seed_batch", "legacy"):
            started = time.perf_counter()
            with _query_phase(query_state, "seed"):
                (_seed_rows_legacy if phase == "legacy" else _seed_rows)(db, count, empty_ratio)
            result["seed_s"] = time.perf_counter() - started
        from .models import Candidate
        from sqlalchemy import select
        if phase in ("dedupe", "legacy"):
            with _query_phase(query_state, "dedupe"):
                target = db.scalar(select(Candidate).order_by(Candidate.id.desc()).limit(1))
                started = time.perf_counter()
                dedupe = tilik.check_duplicates(db, target)
            result.update(dedupe_s=time.perf_counter() - started,
                          dedupe_verdict=dedupe["verdict"],
                          dedupe_output_digest=_output_digest(dedupe),
                          dedupe_output_fields=sorted(_canonical_output(dedupe)),
                          dedupe_snapshot_digest=_output_digest(_dedupe_snapshot(db)))
            if os.environ.get("SIBERTRACE_KORELASI_FULL_OUTPUT") == "1":
                result["dedupe_full_output_digest"] = _output_digest(
                    _full_dedupe_output(db, tilik))
        if phase in ("correlation", "correlation_persist", "legacy"):
            with _query_phase(query_state, "correlation"):
                started = time.perf_counter()
                korelasi = lacak.analyze(db, persist=phase == "correlation_persist")
            if phase == "correlation_persist":
                with _query_phase(query_state, "serialization"):
                    korelasi["relasi"] = [
                        lacak.serialize_relation(db, rel)
                        for rel in db.scalars(select(lacak.LacakRelation)).all()
                    ]
            result.update(correlation_s=time.perf_counter() - started,
                          pairs=korelasi["pasangan"],
                          correlation_output_digest=_output_digest(korelasi),
                          correlation_output_fields=sorted(_canonical_output(korelasi)))
        db.rollback()
        final_io = _proc_io(os.getpid())
        dataset_signature = _dataset_signature(db)
        current, peak = tracemalloc.get_traced_memory()
        result.update({
            "kandidat": count,
            "phase": phase,
            "empty_fingerprint_ratio": empty_ratio,
            "bootstrap_s": time.perf_counter() - bootstrap_start,
            "run_parameters": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "cpu_count": os.cpu_count(),
                "sample_interval_s": sample.get("interval_s"),
                "batch": BATCH,
                "count": count,
                "phase": phase,
                "empty_fingerprint_ratio": empty_ratio,
            },
            "phase_initial_rss_kib": initial_rss,
            "dataset_signature": dataset_signature,
            "process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            **_proc_memory(os.getpid()),
            "sampled_peak_process_tree_rss_kib": sample.get("rss_kib"),
            "sampled_peak_process_tree_pss_kib": sample.get("pss_kib"),
            "memory_sample_interval_s": sample.get("interval_s"),
            "memory_sampling_limitations": "sampled process tree; peaks between samples may be missed",
            "root_process_peak_rss_kib": resource.getrusage(
                resource.RUSAGE_SELF).ru_maxrss,
            "python_alloc_current_bytes": current,
            "python_alloc_peak_bytes": peak,
            "cpu_s": time.process_time() - started_cpu,
            "wall_s": time.perf_counter() - started_wall,
            "throughput_candidates_s": count / max(time.perf_counter() - started_wall, 1e-12),
            "query_counts": {
                "total": query_state["total"],
                "phase": query_state["phase_counts"],
                "operation": query_state["operation_counts"],
            },
            "query_count": query_state["total"],
            "native_alloc_bytes": None,
            "db_bytes": settings.db_path.stat().st_size,
            "disk_read_bytes": ((final_io["read_bytes"] - initial_io["read_bytes"])
                                if final_io is not None and initial_io is not None else None),
            "disk_write_bytes": ((final_io["write_bytes"] - initial_io["write_bytes"])
                                 if final_io is not None and initial_io is not None else None),
        })
        sample_stop.set()
        sampler.join()
        return result
    finally:
        if "sample_stop" in locals():
            sample_stop.set()
            sampler.join()
        try:
            tracemalloc.stop()
        except UnboundLocalError:
            pass
        db.close()
        engine.dispose()


def main() -> None:
    if os.environ.get("SIBERTRACE_KORELASI_CHILD"):
        count = int(os.environ["SIBERTRACE_KORELASI_CHILD"])
        phase = os.environ.get("SIBERTRACE_KORELASI_PHASE", "legacy")
        process_initial_rss = _rss_kib(open(f"/proc/{os.getpid()}/status").read())
        result = _run(count, os.environ["SIBERTRACE_KORELASI_DIR"], phase)
        result["process_initial_rss_kib"] = process_initial_rss
        print(json.dumps(result))
        return
    sizes = SIZES
    if "--sizes" in sys.argv:
        sizes = tuple(int(x) for x in sys.argv[sys.argv.index("--sizes") + 1].split(","))
    ratios = (0.0,)
    if "--empty-ratios" in sys.argv:
        ratios = tuple(float(x) for x in sys.argv[sys.argv.index("--empty-ratios") + 1].split(","))
    full_output = "--full-output" in sys.argv
    with _benchmark_lock():
        root = tempfile.mkdtemp(prefix="sibertrace-korelasi-", dir=os.environ.get("TMPDIR"))
        results = []
        try:
            for count in sizes:
                for ratio in ratios:
                    def run_phase(phase: str, variant: str) -> dict:
                        env = dict(os.environ, SIBERTRACE_KORELASI_CHILD=str(count),
                                   SIBERTRACE_KORELASI_DIR=root,
                                   SIBERTRACE_KORELASI_PHASE=phase,
                                   SIBERTRACE_KORELASI_VARIANT=variant,
                                   SIBERTRACE_KORELASI_EMPTY_RATIO=str(ratio),
                                   SIBERTRACE_KORELASI_FULL_OUTPUT="1" if full_output else "0")
                        launch = time.perf_counter()
                        child = subprocess.run([sys.executable, "-m", "sibertrace.bench_korelasi"],
                                               env=env, check=True, capture_output=True, text=True)
                        data = json.loads(child.stdout.strip().splitlines()[-1])
                        data["child_launch_wall_s"] = time.perf_counter() - launch
                        return data

                    results.append(run_phase("legacy", f"{count}-{ratio}-legacy"))
                    seed = run_phase("seed_batch", f"{count}-{ratio}-seed")
                    results.append(seed)
                    baseline_db = os.path.join(root, f"{count}-{ratio}-seed", "sibertrace_simulasi.db")
                    for phase in ("dedupe", "correlation"):
                        variant = f"{count}-{ratio}-{phase}"
                        variant_dir = os.path.join(root, variant)
                        os.makedirs(variant_dir, exist_ok=True)
                        import sqlite3
                        target_db = os.path.join(variant_dir, "sibertrace_simulasi.db")
                        with sqlite3.connect(baseline_db) as source, sqlite3.connect(target_db) as target:
                            source.backup(target)
                        results.append(run_phase(phase, variant))
                    legacy = results[-4]
                    dedupe = results[-2]
                    correlation = results[-1]
                    equivalence = {
                        "dataset_signature": legacy.get("dataset_signature") == seed.get("dataset_signature") ==
                                             dedupe.get("dataset_signature") == correlation.get("dataset_signature"),
                        "dedupe_verdict": legacy.get("dedupe_verdict") == dedupe.get("dedupe_verdict"),
                        "pair_count": legacy.get("pairs") == correlation.get("pairs"),
                        "dedupe_output": legacy.get("dedupe_output_digest") == dedupe.get("dedupe_output_digest"),
                        "correlation_output": legacy.get("correlation_output_digest") ==
                                              correlation.get("correlation_output_digest"),
                    }
                    if full_output:
                        equivalence["dedupe_full_output"] = (
                            legacy.get("dedupe_full_output_digest") ==
                            dedupe.get("dedupe_full_output_digest"))
                    for row in results[-4:]:
                        row["output_equivalence"] = equivalence
        finally:
            shutil.rmtree(root, ignore_errors=True)
    report = json.dumps(results, indent=2)
    if "--output" in sys.argv:
        output = sys.argv[sys.argv.index("--output") + 1]
        with open(output, "w", encoding="utf-8") as f:
            f.write(report + "\n")
    print(report)


if __name__ == "__main__":
    main()
