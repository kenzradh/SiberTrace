"""Kontrak benchmark dedupe/korelasi pada ukuran kecil."""
from __future__ import annotations


def test_bench_korelasi_kontrak(tmp_path):
    from sibertrace.bench_korelasi import _run

    hasil = _run(300, str(tmp_path))
    assert hasil["kandidat"] == 300
    assert hasil["dedupe_verdict"] in {"unik", "duplikat"}
    assert hasil["dedupe_s"] >= 0
    assert hasil["korelasi_s"] >= 0
    assert hasil["pasangan"] >= 0
    assert hasil["db_mb"] >= 0
    assert hasil["rss_peak_mb"] > 0
