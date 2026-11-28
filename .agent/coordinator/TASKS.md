# Tugas dual agent

Baseline: `5ad579b`, default simulasi; jaringan investigasi dan AI aplikasi tetap nonaktif.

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

Status sah: Pending, Assigned, In Progress, Blocked, Review Required, Testing, Verified, Completed, Rejected.
