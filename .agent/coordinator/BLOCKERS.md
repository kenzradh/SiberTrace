# Blockers

| ID | Blocker | Owner | State / next evidence |
|---|---|---|---|
| RV007-01 | Historical review claimed model/index drift and cited old integration state. | PRIME | **Resolved as stale report for current checkout `c2467f9`:** model columns in `TilikRecord` and `TilikOfficialCheck` have no index; 0007 adds columns only. No index migration created. Historical reviewer claim retained in `docs/security/RV-007.md` as superseded. |
| RV007-02 | Migration data-preservation acceptance needs explicit 0006→head representative-row regression. | PRIME | Existing test covers fresh upgrade and partial 0007 schema reconciliation; add and run legacy-row preservation assertions, graph/head and model-schema checks. |
| RV007-03 | ST-018 process termination recovery not proven; current test only ages heartbeat in DB. | PRIME | Add subprocess crash/recovery regression if safely reproducible; existing tests cover claims, fencing and concurrent cycle exclusion. |
| RV007-04 | ST-013, ST-014, ST-016 acceptance evidence incomplete. | PRIME | Inspect behavior and write differential/scope/checkpoint tests where gaps confirmed. |
| RV007-05 | ST-015 provider DNS pinning and live-network acceptance unresolved. | PRIME | Keep external provider/network disabled; only offline/static validation without external calls. |
| RV007-06 | Rust toolchain absent locally; no cached Rust dependencies. | PRIME | Keep Python fallback; profile current hotspots first. External install remains unneeded/unperformed until approved local package becomes available. |
| RV007-07 | Go NADI is untracked, lacks queued backpressure and OS-enforced quotas; tests do not prove production resource telemetry. | PRIME | Prototype only; keep offline and standalone until lifecycle, limitations, and integration contract verified. |

Historical agent ownership/branch assignments and test results are not current checkout evidence. Shared resource lock remains mandatory for test/benchmark workloads.
