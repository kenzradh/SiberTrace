# PERF-001

- Pemilik: Agent 02
- Branch: `agent-02/perf-benchmark`
- Baseline kode: `a98543f2fd38a329c46bf8def64d4dfb91434f58`
- Status: Candidate ready; heavy benchmark 1.000+ menunggu explicit shared-slot approval

## Perubahan

- `sibertrace/bench_korelasi.py`
  - pertahankan `legacy`
  - pisahkan `seed_batch`, `dedupe`, `correlation`
  - SQLite backup untuk input fase compute identik
  - bounded seed `BATCH=1_000`, `expunge_all()` per batch
  - query count, CPU/wall, RSS/PSS, process-tree sampling, `tracemalloc`, `/proc/<pid>/io`
  - dataset signature dan output equivalence
  - `--sizes`, `--output`
  - non-blocking resource lock
- `sibertrace/tests/test_bench_korelasi.py`: 3 helper regression tests

## Bukti aktual

- `python -m py_compile sibertrace/bench_korelasi.py sibertrace/tests/test_bench_korelasi.py`: pass
- `git diff --check`: pass
- `python -m pytest sibertrace/tests/test_bench_korelasi.py -q`: `3 passed`
- Raw JSON: `/tmp/opencode/bench-agent02-100-final.json`
- 100 candidates: all four dataset signatures equal; dedupe verdict and pair count equivalent; legacy pairs `54`; seed batch peak process RSS `89336 KiB`; legacy peak process RSS `92920 KiB`.
- Historical legacy seed reviewed: `db.add_all(records)` occurs once after candidate flush and ID assignment; no repeated add inside record loop.
- Full-output digest covers candidate IDs, relation IDs/pairs, scores, verdicts, signal groups, signal/evidence references, and ordering. Timestamp-only fields excluded.
- Query report separates phase counts (`seed`, `dedupe`, `correlation`, `serialization`) and operation counts (`persistence`, `evidence_retrieval`).
- Empty fingerprint CLI: `--empty-ratios 0,0.25,0.5,0.75,1`; fixture inserts `sisir` rows only for empty fingerprints.
- Lock opens existing inode with `r+`, uses nonblocking `fcntl.flock`, writes PID/owner/start/command metadata, and holds descriptor through child runs.

## Limitations

- No production `lacak.py` changes; Agent 01 coordination pending.
- `native_alloc_bytes` unavailable; remains `null`.
- `/proc/<pid>/io` reports zero for cached 100-candidate run.
- 1.000+ benchmark not run while Agent 01 full pytest holds CPU/resource pressure.
- Current branch has no Rust/Maturin toolchain (`cargo`, `rustc`, `maturin` unavailable); no native scaffold added without measured bottleneck.

## Remediation evidence

- Legacy `db.add_all(records)` placement matches historical implementation: once after candidate flush and record ID assignment. Regression checks 12 candidates → 12 records.
- Full-output canonical digest includes identity, scores, verdict, signal groups, signal/evidence references, and deterministic list order; volatile timestamps excluded.
- Query counts expose `phase` and `operation` maps. `persist=True` path regression covers persistence and serialization buckets.
- Memory output reports root peak separately from process-tree RSS/PSS; unavailable values remain `null`; default sampling interval `0.05 s` is recorded with limitation text.
- Artifact copy: `.agent/artifacts/bench-agent02-100-pre-digest.json`; SHA-256 `a78c3833ed29ce57e95e37d0215c5042d7d59b80019819f976386e7efc9778ad`.
- Fresh lightweight verification: `11 passed`; `py_compile` and `git diff --check` pass.
