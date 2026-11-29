# Blockers

| ID | Blocker | Owner | State / next evidence |
|---|---|---|---|
| RV007-01 | Agent 03 review was source-only; migration/model index parity still needs disposition. | Agent 01 | Agent 03 now returns ST-009 PASS and follow-up ST-010/ST-011 PASS. Full suite 937 passed. Reviewer noted `TilikRecord.status_pemblokiran_resmi` model has `index=True`, migration creates no index. |
| RV007-02 | Agent 02 profiling scope/branch not acknowledged; their benchmark worktree already has uncommitted edits. | Agent 01 coordination | Ask Agent 02 to confirm boundaries and baseline before any profiling. Do not run heavy benchmarks concurrently. |
| RV007-03 | Agent 04 Go prototype/IPC ownership not acknowledged; worktree contains existing untracked files. | Agent 01 coordination | Ask Agent 04 to confirm; preserve existing files. |
| RV007-04 | Decide whether TilikRecord block-status column/index remains required or should be removed. | Agent 01 | Avoid model/migration schema drift; preserve migration history if index addition requires new revision. |
| RV007-05 | Scope ST-012..ST-018 remains unverified. | Agent 01 | Continue after material approval/P0 integration checkpoint. |

Rust/Go toolchains unavailable on primary PATH at inventory (`command -v cargo` and `command -v go` returned none); no compile status can be claimed until a valid local toolchain is confirmed. No actual network integration authorized.
