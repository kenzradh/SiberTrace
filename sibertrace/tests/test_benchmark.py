"""Benchmark cepat (tanpa pipeline penuh) — validasi kontrak hasil."""
import json


def test_bench_deterministik():
    from sibertrace.nalar import classify
    c1 = classify("Slot Gacor", "", "slot gacor hari ini, deposit minimum, withdraw cepat",
                  "gamblax.co.id", 200)
    c2 = classify("Slot Gacor", "", "slot gacor hari ini, deposit minimum, withdraw cepat",
                  "gamblax.co.id", 200)
    assert c1.total == c2.total
    assert c1.kategori == c2.kategori
