# Progres — SiberTrace v0.2

Pembaruan **2026-11-29**. **Phase 1 stabil; belum competition-ready penuh.** Suite terbaru **681 passed in 37.02s** (Python 3.14 lokal); CI hijau `47b81f2` (run `46177682405`). Browser E2E Chromium offline impor→investigasi→review→ekspor PASS. Lock berhash, hard deadline jaringan, backup crash-safe, `BEGIN IMMEDIATE`, dan race impor/review/kirim laporan sudah diuji. Detail batas dan gate terbuka ada di `docs/REMEDIATION.md`.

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
| ST-001 | Deployment proxy/HTTPS final; expiry/scope/timestamp masa depan sudah ditutup. |
| ST-002 | Breaker lintas host/NFS dan reset operasional; hard deadline child sudah diuji. |
| ST-003–ST-007 | Proxy/HTTPS deployment; filesystem TOCTOU bukti dan provider nyata tetap residual. |
| ST-008 | Heartbeat lintas host/NFS; efek luar DB setelah lease hilang. |
| P1 impor/AI | Continuity billing terhadap provider nyata; provider eksternal tidak diuji. Konkurensi impor sudah diuji. Ledger sudah ikut backup/restore. |
| P1 Nalar/UI/install | Release workflow saat tag dan upgrade drift; E2E UI impor→review→ekspor sudah PASS offline. |
| Rilis | Commit/push, persetujuan akhir, arsip ulang dari commit final. |

## Rujukan

- [Acceptance ST-001–ST-008 dan P1](AUDIT-IMPLEMENTASI.md), [hasil pengujian](HASIL-PENGUJIAN.md).
- [Temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md), [otorisasi](docs/AUTHORIZATION.md).
- [Backup/restore](docs/BACKUP-RESTORE.md), [ledger koordinator](.agent/coordinator/COMPLETION.md).

Tidak ada izin tersirat untuk target nyata atau AI eksternal. Simulasi/fixture tetap jalur validasi default; pengiriman laporan manual. Tugas dokumentasi tidak melakukan commit/push; integrasi rilis dikerjakan koordinator.
