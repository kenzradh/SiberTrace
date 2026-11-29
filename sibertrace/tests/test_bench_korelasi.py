from sibertrace.bench_korelasi import (
    LOCK_PATH,
    _benchmark_lock,
    _canonical_output,
    _empty_fingerprint_indices,
    _output_digest,
    _percentile,
    _rss_kib,
)


def test_bench_korelasi_contract(tmp_path):
    from sibertrace.bench_korelasi import _run

    result = _run(300, str(tmp_path))
    assert result["kandidat"] == 300
    assert result["dedupe_verdict"] in {"unik", "duplikat", "kemiripan_konten", "perlu_review"}
    assert result["dedupe_s"] >= 0
    assert result["correlation_s"] >= 0
    assert result["pairs"] >= 0
    assert result["db_bytes"] >= 0
    assert result["process_peak_rss_kib"] > 0


def test_legacy_seed_inserts_each_record_once(tmp_path):
    import sqlite3

    from sibertrace.bench_korelasi import _run

    _run(12, str(tmp_path), "legacy")
    db_path = tmp_path / "baseline" / "sibertrace_simulasi.db"
    with sqlite3.connect(db_path) as db:
        assert db.execute("select count(*) from candidates").fetchone()[0] == 12
        assert db.execute("select count(*) from tilik_records").fetchone()[0] == 12


def test_percentile_uses_nearest_rank():
    assert _percentile([1, 2, 3, 4, 5], 0.95) == 5


def test_rss_kib_converts_linux_proc_status():
    assert _rss_kib("Name:\tpython\nVmRSS:\t2048 kB\n") == 2048


def test_rss_kib_missing_returns_none():
    assert _rss_kib("Name:\tpython\n") is None


def test_output_digest_covers_relation_identity_scores_and_evidence():
    first = {"relasi": [{
        "candidate_id": 2,
        "blocked_candidate_id": 1,
        "relationship_score": 0.6,
        "risk_score": 0.2,
        "evidence_score": 0.5,
        "verdict": "perlu_review",
        "signal_groups": 2,
        "signals": [{"kode": "judul_sama", "rujukan": "https://new/"}],
        "evidence": [{"jenis": "judul_sama", "rujukan": "https://blocked/"}],
    }]}
    second = {"relasi": [{
        **first["relasi"][0],
        "relationship_score": 0.7,
    }]}
    assert _canonical_output(first) != _canonical_output(second)
    assert _output_digest(first) != _output_digest(second)


def test_output_digest_ignores_volatile_checked_at_only():
    first = {"candidate_id": 1, "verdict": "unik", "checked_at": "one"}
    second = {"candidate_id": 1, "verdict": "unik", "checked_at": "two"}
    assert _output_digest(first) == _output_digest(second)


def test_empty_fingerprint_ratio_uses_deterministic_prefix():
    assert _empty_fingerprint_indices(100, 0.0) == set()
    assert _empty_fingerprint_indices(100, 0.25) == set(range(25))
    assert len(_empty_fingerprint_indices(100, 1.0)) == 100


def test_benchmark_lock_writes_owner_metadata(tmp_path, monkeypatch):
    import os

    import sibertrace.bench_korelasi as bench

    monkeypatch.setattr(bench, "LOCK_PATH", str(tmp_path / "bench.lock"))
    with open(bench.LOCK_PATH, "w", encoding="ascii"):
        pass
    inode = os.stat(bench.LOCK_PATH).st_ino
    with _benchmark_lock():
        assert os.stat(bench.LOCK_PATH).st_ino == inode
        metadata = open(bench.LOCK_PATH, encoding="ascii").read()
        assert f"pid=" in metadata
        assert "owner=" in metadata
        assert "started_at=" in metadata
        assert "command=" in metadata


def test_run_reports_phase_query_buckets_and_sampling(tmp_path, monkeypatch):
    from sibertrace.bench_korelasi import _run

    monkeypatch.setenv("SIBERTRACE_KORELASI_SAMPLE_INTERVAL_S", "0.01")
    result = _run(20, str(tmp_path), "legacy")
    phase_counts = result["query_counts"]["phase"]
    assert phase_counts["seed"] > 0
    assert phase_counts["dedupe"] > 0
    assert phase_counts["correlation"] > 0
    assert result["memory_sample_interval_s"] == 0.01
    assert result["memory_sampling_limitations"]
    assert result["run_parameters"]["count"] == 20


def test_persist_correlation_reports_persistence_and_serialization(tmp_path, monkeypatch):
    from sibertrace.bench_korelasi import _run

    monkeypatch.setenv("SIBERTRACE_KORELASI_VARIANT", "persist")
    _run(20, str(tmp_path), "seed_batch")
    result = _run(20, str(tmp_path), "correlation_persist")
    phase_counts = result["query_counts"]["phase"]
    operation_counts = result["query_counts"]["operation"]
    assert phase_counts["correlation"] > 0
    assert operation_counts["persistence"] > 0
    assert phase_counts["serialization"] > 0
    assert result["correlation_output_digest"]
