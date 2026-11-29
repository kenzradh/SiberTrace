# Blockers

| ID | Blocker | Owner | State / next evidence |
|---|---|---|---|
| RV007-01 | Historical review claimed model/index drift and cited old integration state. | PRIME | **Resolved as stale report for current checkout `c2467f9`:** model columns in `TilikRecord` and `TilikOfficialCheck` have no index; 0007 adds columns only. No index migration created. Historical reviewer claim retained in `docs/security/RV-007.md` as superseded. |
| RV007-02 | Migration data preservation. | PRIME | Regression passed at `9eb7603`: fresh, single head, partial reconciliation and representative rows through 0006→0007→0008. |
| RV007-03 | ST-018 recovery at individual cycle stage boundaries. | PRIME | SIGKILL after a committed claim and checkpoint is covered, with synthetic lease expiry. Stage-boundary replay and idempotency remain open. |
| RV007-04 | ST-013, ST-014, ST-016 acceptance evidence incomplete. | PRIME | Inspect behavior and write differential/scope/checkpoint tests where gaps confirmed. |
| RV007-05 | ST-015 provider DNS pinning and live-network acceptance unresolved. | PRIME | Keep external provider/network disabled; only offline/static validation without external calls. |
| RV007-06 | Rust toolchain absent locally; no cached Rust dependencies. | PRIME | Keep Python fallback; profile current hotspots first. External install remains unneeded/unperformed until approved local package becomes available. |
| RV007-07 | Go NADI lacks queued backpressure and OS-enforced quotas; tests do not prove production resource telemetry or Windows lifecycle. | PRIME | Committed as standalone prototype at `a41dcff` with gofmt/vet/build/unit/race/benchmark evidence. Not integrated; keep offline and independent. |

Historical agent ownership/branch assignments and test results are not current checkout evidence. Shared resource lock remains mandatory for test/benchmark workloads.
