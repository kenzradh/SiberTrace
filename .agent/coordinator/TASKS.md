# Tugas koordinasi SiberTrace

Baseline RV-007: `06131d8d507c98f01d2b5955a985a849fdb65495`; current branch `agent-01/rv007`.
Default simulasi; jaringan investigasi dan AI aplikasi tetap nonaktif.

| ID | Pemilik | Tujuan | Status |
|---|---|---|---|
| SP-001 | Agent 02 | Review independen ST-001..ST-008, tanpa eksekusi kode | Review Required |
| PR-001 | Agent 01 | Regresi backup/restore: cegah overwrite dan backup kosong | Verified |
| PR-002 | Agent 01 | Verifikasi dan perbaikan F-1/F-2; regresi F-5 biasa | Verified |
| PR-003 | Agent 01 | Cancel terbaru dan fencing kepemilikan worker, F-3/F-4 | Verified |
| RV-002 | Agent 02 | Review statis diff PR-003 | Completed |
| PR-004 | Agent 01 | Batas dekompresi, deadline kooperatif, breaker pipeline F-6/F-7 | Verified |
| RV-003 | Agent 02 | Review statis diff PR-004 | Completed |
| PR-005 | Agent 01 | F-8: matriks mode, timestamp, jadwal dan kill switch fail-closed | Verified |
| RV-004 | Agent 02 | Review statis diff PR-005 | Completed |
| RV-001 | Agent 02 | Review diff backup dan F-1/F-2 sebelum integrasi | Completed |
| IN-001 | Agent 01 | Review temuan, tes gabungan, dokumentasi, push | Pending |
| RV-007-01 | Agent 01 | ST-009..ST-011: official-block semantics, evidence integrity, operation failure state | Review Required |
| RV-007-02 | Agent 03 | Independent review/reproduction of RV-007-01 after handoff | PASS, source review (follow-up findings closed) |
| RV-007-03 | Agent 02 | Inventory/profile benchmark and Rust preparation only; no production edits | Assigned, confirmation pending |
| RV-007-04 | Agent 04 | Inventory scheduler and propose Go IPC contract; isolated prototype only | Assigned, confirmation pending |
| PERF-001 | Agent 02 | Harness fase seed/dedupe/korelasi, metrik resource, equivalence, lock | Review Required |

Status sah: Pending, Assigned, In Progress, Blocked, Review Required, Testing, Verified, Completed, Rejected.

RV-007-03/04 inventory requests were dispatched by coordinator; no recipient acceptance or result/handoff is recorded yet. Agent 03 source review results recorded in `.agent/coordinator/HANDOFF.md`; it did not execute tests. Existing branch/worktree is not acceptance evidence. See `.agent/coordinator/OWNERSHIP.md`, `INTERFACES.md`, and `HANDOFF.md`.
