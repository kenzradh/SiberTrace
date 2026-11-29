# Coordination status — RV-007

Updated: 2026-11-29; reconciled against checkout `c2467f94b73911eeadc0bf2e4c74f5d8c7440357`.

## Current source facts
- Active local integration branch is `integration/prime`; older agent branch/worktree statuses below are historical, not current checkout truth.
- Alembic graph is linear: `9102b9a97943` → `0002` → `0003` → `0004` → `0005` → `0006_tilik_official_ref_unique` → `0007_official_block_status` → `0008_operasi_claim_cycle` (single head by source graph inspection; fresh DB test must verify runtime head).
- `0007_official_block_status.py` conditionally adds `status_pemblokiran_resmi` to `tilik_official_checks` and `tilik_records`; it adds no index. `TilikRecord` and `TilikOfficialCheck` model columns have no `index=True`. Therefore prior model/index drift report is stale for this checkout; no index migration is warranted absent demonstrated query/performance requirement.
- `0008_operasi_claim_cycle.py` conditionally adds `claim_token` and `claim_heartbeat_at`, copying legacy `heartbeat_at` when present. `OperationRun` maps those columns. Regression covers claim exclusion, stale claim reclaim, stale-owner fencing, concurrent cycles, and SIGKILL after a committed claim/checkpoint. The SIGKILL test ages the claim in SQLite before reclaim; it does not prove recovery at every stage boundary.
- Migration tests cover a fresh upgrade, single head, partial-schema reconciliation and explicit 0006→0007→0008 preservation of historical rows, official blocking status and legacy heartbeat.

## Evidence state
- Full isolated suite on final docs commit SHA `d4feb08630eda716af3009e6d8c2372c5ff74954`: **970 passed, 0 failures/errors/skips, 115.02 s**; exit `0`; JUnit has `tests=970`, `errors=0`, `failures=0`, `skipped=0`. Artifacts: `/home/rooft26/.local/state/sibertrace/runs/prime.ECCJuYmj`, including `source.sha`, `source.sha256`, `results.xml`, `stdout`, `stderr`, `test.command`, `inputs.sha256`, `SHA256SUMS` (self-verified).
- Whole-metadata parity check against migrated head: `PASS tables=36` for columns, model indexes and unique constraints. Helper: `/tmp/opencode/prime-schema-check.py`; executed read-only, offline, under shared lock.
- Earlier 937/967-test runs and agent reviews remain bound only to their original SHAs.
- Browser E2E peak evidence: `/tmp/opencode/prime-browser-peak.kcqQzeI4`; standalone smoke passed, measured peak 16 processes/144 threads. Browser remains serialized; 2 GiB `RLIMIT_AS` is not applied to Chromium.
- Go NADI standalone prototype committed as `a41dcff`; no production wiring. Fresh validation used Go 1.27.4, offline module settings, `GOMAXPROCS=2`, `-p=1`, shared lock; raw logs and checksums at `/tmp/opencode/prime-nadi.5oD86H7o`. Benchmarks are prototype microbenchmarks only. Rust compiler/Cargo/PyO3/Maturin/cache absent; retain Python fallback and profile before considering external toolchain installation.
- Owner authorized all remaining local roadmap work; no push, main merge, public release, external providers, paid APIs, or live-target scanning without separate approval. Self-review is not independent audit.

See `HANDOFF.md`, `BLOCKERS.md`, `TASKS.md` for current execution and remaining evidence.
