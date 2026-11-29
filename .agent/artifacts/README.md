# PERF-001 benchmark artifacts

## Historical raw run

- File: `bench-agent02-100-pre-digest.json`
- SHA-256: `a78c3833ed29ce57e95e37d0215c5042d7d59b80019819f976386e7efc9778ad`
- Command: `TMPDIR=/tmp/opencode python -m sibertrace.bench_korelasi --sizes 100 --output /tmp/opencode/bench-agent02-100-final.json`
- Candidate count: `100`
- Phases: `legacy`, `seed_batch`, `dedupe`, `correlation`
- Dataset signatures: equal across four phases
- Initial output checks: dedupe verdict equal; relation pair count equal (`54`)

## Measurement contract

- Child process per phase; compute phases use SQLite backup of seed DB.
- Root RSS: `resource.getrusage(RUSAGE_SELF).ru_maxrss`.
- Process-tree RSS/PSS: `/proc` traversal; sampled every `50 ms` by default.
- Sampling can be changed with `SIBERTRACE_KORELASI_SAMPLE_INTERVAL_S`.
- Sampling limitation: peaks between samples can be missed.
- Disk I/O: `/proc/<pid>/io` deltas; `null` when either endpoint unavailable.
- Python allocation: `tracemalloc`; native allocation remains `null`.
- Query counts: phase buckets plus operation buckets for persistence and evidence retrieval.
- Full differential mode: add `--full-output`; canonical digest covers IDs, pairs, scores, verdicts, signal groups, signal/evidence references, and list ordering. Timestamp-only fields are excluded.

## Scheduling

- Shared lock: `/tmp/opencode/sibertrace-benchmark.lock`.
- Lock method: open existing inode with `r+`, nonblocking `fcntl.flock(LOCK_EX | LOCK_NB)`, hold descriptor for full parent/child run.
- No 1,000+ run is included here. Explicit shared-slot approval and candidate freeze remain required.
