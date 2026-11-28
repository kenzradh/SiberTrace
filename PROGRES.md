# Progres — SiberTrace v0.2

Pembaruan **2026-11-28**. **Belum selesai; belum competition-ready.** Suite gabungan koordinator **457 passed in 27.08s**, bukan penjumlahan tes paralel. Review independen batch selesai dan tiga temuan integrasi diperbaiki dengan RED/GREEN. Heartbeat file mtime, recovery live/stale, dan claim multiproses berregresi. Browser smoke enam halaman/login/impor/DOM aman PASS. Wheel build/migrasi/seed/frontend smoke PASS. Detail batas dan gate terbuka ada di `docs/REMEDIATION.md`.

## Posisi saat ini

- Backend FastAPI/SQLite dan frontend Vanilla JS dipertahankan; hardening tanpa rebuild.
- Regresi terbatas tersedia untuk mode/izin, batas fetch, hash bukti, worker fencing dan konflik impor. Review historis bukan review final seluruh rilis.
- Review independen batch selesai; guard simulasi AI, kutipan palsu, impor, lifecycle laporan, CSRF, reviewer fencing, budget dan recovery heartbeat memiliki regresi suite.
- Klaim lama “semua P0 selesai”, “benchmark nyata” dan “26 tes final” dicabut. Benchmark memakai fixture sintetis yang telah dituning.
- Seluruh 13 nama modul dipertahankan. Mata/OCR dan Jaring/relasi domain masih rencana, bukan fitur selesai.

## Pending sebelum rilis

| Scope | Acceptance tersisa |
|---|---|
| ST-001 | Expiry/scope izin berjangka; timestamp masa depan. |
| ST-002 | Strict timeout langsung dan breaker lintas worker; batas kooperatif/lokal harus tetap disebut. |
| ST-003–ST-007 | Aksi bisnis allowed diuji terpisah; proxy/HTTPS deployment dan race lintas sesi belum. |
| ST-008 | Heartbeat lintas host/NFS; efek luar DB setelah lease hilang. |
| P1 impor/AI | Konkurensi writer simultan; continuity billing terhadap provider nyata; provider eksternal tidak diuji. Ledger sudah ikut backup/restore. |
| P1 Nalar/UI/install | Lock dependensi + fresh resolver + Python minimum; E2E UI impor→review→ekspor penuh. |
| Rilis | Commit/push, persetujuan akhir; arsip allowlist+manifest+testzip sudah dibangun. |

## Rujukan

- [Acceptance ST-001–ST-008 dan P1](AUDIT-IMPLEMENTASI.md), [hasil pengujian](HASIL-PENGUJIAN.md).
- [Temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md), [otorisasi](docs/AUTHORIZATION.md).
- [Backup/restore](docs/BACKUP-RESTORE.md), [ledger koordinator](.agent/coordinator/COMPLETION.md).

Tidak ada izin tersirat untuk target nyata atau AI eksternal. Simulasi/fixture tetap jalur validasi default; pengiriman laporan manual. Tugas dokumentasi tidak melakukan commit/push; integrasi rilis dikerjakan koordinator.
