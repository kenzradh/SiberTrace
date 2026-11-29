# RUANG — resource queue

Baseline: `a98543f2fd38a329c46bf8def64d4dfb91434f58`; branch `agent-06/ruang`.

| Order | Work | Class | Dependency | State |
|---|---|---|---|---|
| 1 | Static frontend/API inventory; CSS/markup and request lifecycle changes; syntax and focused contract checks | LIGHT | Actual API paths from checked-in router + frontend only | Implemented; static checks pass |
| 2 | Browser smoke for 12 routes/auth, request cancellation/polling behavior | MEDIUM | LIGHT implementation; coordinate capacity | Waiting: shared lock currently owned by `commander-medium-queue` / `atlas-targeted-regressions` |
| 3 | Responsive/accessibility inspection in browser | MEDIUM | Design system markup/styles | Waiting for capacity |
| 4 | Cold/warm navigation performance, heap/Long Tasks, table/graph workload benchmark | HEAVY | Smoke stable; synthetic local fixtures; exclusive resource lock | Waiting for exclusive lock |
| 5 | Full pytest regression | HEAVY | UI/browser regression candidate stable | Waiting for exclusive lock |
| 6 | Accessibility re-check, final benchmark report, ATLAS/TAMENG handoff | MEDIUM/LIGHT | Evidence from 2–5 | Waiting for prior work |

COMMANDER policy: LIGHT may run in parallel; MEDIUM coordinated to capacity; HEAVY requires exclusive lock. Do not block unrelated agent work.

API contract confirmation from ATLAS: not recorded yet. Do not invent or change endpoints. Frontend scope remains UI only.
