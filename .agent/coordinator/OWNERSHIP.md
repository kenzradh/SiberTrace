# Agent ownership and workspace map

| Agent | Role / ownership | Current worktree and branch | Existing uncommitted work / note |
|---|---|---|---|
| 01 ATLAS | Python, FastAPI, SQLite, correctness, application integration | `/home/rooft26/.local/share/opencode/worktree/3122bb/sibertrace-rv007` — `agent-01/rv007`; `/home/rooft26/.local/share/opencode/worktree/3122bb/agent-01-phase1` — `agent-01/phase1` | RV-007 edits in isolated branch; phase1 existing work untouched. |
| 02 CORE | Rust native computation, profiling, algorithm/performance benchmarks | `/home/rooft26/.local/share/opencode/worktree/3122bb/agent-02-performance` — `agent-02/perf-benchmark` | Existing edits: `sibertrace/bench_korelasi.py`, `sibertrace/tests/test_bench_korelasi.py`. No RV-007 acceptance recorded. |
| 03 TAMENG | Independent audit, reproduction, regression tests, quality gate | `/home/rooft26/.local/share/opencode/worktree/3122bb/agent-03-quality-assurance` — detached `06131d8` | Clean at inventory; no RV-007 acceptance recorded. Request separate branch `agent-03/rv007-review` only after Agent 03 confirms. |
| 04 NADI | Go supervisor, resource governance, hardware, scheduling prototype, IPC | `/home/rooft26/.local/share/opencode/worktree/3122bb/agent04-nadi` — `agent/04-nadi` | Existing untracked `.agent/coordinator/NADI-CONTRACT.md`, `engines/`; preserve. No RV-007 acceptance recorded. |

Other preserved workspaces: `main` at `/home/rooft26/security`; `agent/specialist` at `.../sibertrace-specialist`; `feature/ai-provider-center` at `/home/rooft26/sibertrace-ai`. Do not alter or clean these worktrees.

File boundaries: Agent 01 owns Python business logic/API/auth/SQLite/evidence/human review and `.agent/coordinator/*`. Agent 02 owns Rust source and its Rust tests/benchmark harness; may read Python code, but no production edits to Python during RV-007. Agent 03 owns review notes and independent test additions on its own branch; no production fixes. Agent 04 owns Go source/IPC prototype and its tests; no active Python scheduler/resource-governor replacement without architecture approval. Shared contract edits require Agent 01 coordination; no concurrent heavy benchmark runs.

Branch proposals are not assignments: `agent-02/perf-benchmark` exists and already has edits; Agent 03 branch `agent-03/rv007-review` and Agent 04 branch `agent-04/nadi-prototype` are proposed only. Preserve existing Agent 04 branch `agent/04-nadi`; do not rename it.
