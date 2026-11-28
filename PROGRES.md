# Progres — SiberTrace v0.2

Pembaruan **2026-11-28**. **Belum selesai; belum competition-ready.** Suite gabungan koordinator **659 passed in 36.18s**, bukan penjumlahan tes paralel. Review independen batch selesai dan tiga temuan integrasi diperbaiki dengan RED/GREEN. Heartbeat file mtime, recovery live/stale, dan claim multiproses berregresi. Browser smoke delapan halaman/login/impor/DOM aman PASS; alur AI mock dan kunci Tilik ikut diuji. Wheel build/migrasi/seed/frontend smoke PASS. Detail batas dan gate terbuka ada di `docs/REMEDIATION.md`.

## Posisi saat ini

- Backend FastAPI/SQLite dan frontend Vanilla JS dipertahankan; hardening tanpa rebuild.
- Regresi terbatas tersedia untuk mode/izin, batas fetch, hash bukti, worker fencing dan konflik impor. Review historis bukan review final seluruh rilis.
- Review independen batch selesai; guard simulasi AI, kutipan palsu, impor, lifecycle laporan, CSRF, reviewer fencing, budget dan recovery heartbeat memiliki regresi suite.
- Klaim lama “semua P0 selesai”, “benchmark nyata” dan “26 tes final” dicabut. Benchmark memakai fixture sintetis yang telah dituning.
- Seluruh 13 nama modul dipertahankan. Mata/OCR dan Jaring/relasi domain masih rencana, bukan fitur selesai.
- Pusat penyedia AI (OpenAI-compatible/DeepSeek) selesai untuk jalur mock/offline: kunci terenkripsi, discovery katalog, model aktif tanpa restart, gate egress, dan fallback aman. Provider nyata belum diuji tanpa kredensial/izin.
- Tilik menambahkan deduplikasi, prioritas, antrean, klaim, pengiriman manual dan status resmi terpisah. Ringkasan Kendali diagregasi SQL (121,6 ms pada 100k kandidat).

## Pending sebelum rilis

| Scope | Acceptance tersisa |
|---|---|
| ST-001 | Expiry/scope izin berjangka; timestamp masa depan. |
| ST-002 | Strict timeout langsung; breaker lintas proses sudah DB-backed, lintas host/NFS belum. |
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
