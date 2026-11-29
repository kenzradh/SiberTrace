# Coordination status — RV-007

Updated: 2026-11-29; reconciled against checkout `c2467f94b73911eeadc0bf2e4c74f5d8c7440357`.

## Current source facts
- Active local integration branch is `integration/prime`; older agent branch/worktree statuses below are historical, not current checkout truth.
- Alembic graph is linear: `9102b9a97943` → `0002` → `0003` → `0004` → `0005` → `0006_tilik_official_ref_unique` → `0007_official_block_status` → `0008_operasi_claim_cycle` (single head by source graph inspection; fresh DB test must verify runtime head).
- `0007_official_block_status.py` conditionally adds `status_pemblokiran_resmi` to `tilik_official_checks` and `tilik_records`; it adds no index. `TilikRecord` and `TilikOfficialCheck` model columns have no `index=True`. Therefore prior model/index drift report is stale for this checkout; no index migration is warranted absent demonstrated query/performance requirement.
- `0008_operasi_claim_cycle.py` conditionally adds `claim_token` and `claim_heartbeat_at`, copying legacy `heartbeat_at` when present. `OperationRun` maps those columns. Regression covers claim exclusion, stale claim reclaim, stale-owner fencing, concurrent cycles, and SIGKILL after a committed claim/checkpoint. The SIGKILL test ages the claim in SQLite before reclaim; it does not prove recovery at every stage boundary.
- Migration tests cover a fresh upgrade, single head, partial-schema reconciliation and explicit 0006→0007→0008 preservation of historical rows, official blocking status and legacy heartbeat.

## Evidence state
- Full isolated suite ran against immutable source tree manifest captured at base commit `c2467f94b73911eeadc0bf2e4c74f5d8c7440357` plus uncommitted changes listed in artifact `prime.aMasPxs9`: **970 passed, 0 failures/errors/skips, 116.02 s**. JUnit: `/home/rooft26/.local/state/sibertrace/runs/prime.aMasPxs9/results.xml`; raw stdout/stderr and runner command/config are in same directory. This run occurred before the planned scoped commit; it is evidence for that exact source manifest, not a later tree.
- Earlier 937/967-test runs and agent reviews remain bound only to their original SHAs.
- Browser E2E peak evidence: `/tmp/opencode/prime-browser-peak.kcqQzeI4`; standalone smoke passed, measured peak 16 processes/144 threads. Browser remains serialized; 2 GiB `RLIMIT_AS` is not applied to Chromium.
- Go NADI prototype is untracked under `engines/nadi`; Go 1.27.4 private-toolchain vet/build/test/race evidence is under `/tmp/opencode/nadi-validation-20261129T144535`, bound to base source SHA `4c0ee3b`; no commit yet. Rust compiler/Cargo/PyO3/Maturin/cache absent from local inventory; retain Python fallback and profile before considering external toolchain installation.
- Owner authorized all remaining local roadmap work; no push, main merge, public release, external providers, paid APIs, or live-target scanning without separate approval. Self-review is not independent audit.

See `HANDOFF.md`, `BLOCKERS.md`, `TASKS.md` for current execution and remaining evidence.
