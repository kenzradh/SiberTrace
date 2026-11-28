# Progres — SiberTrace v0.2

Pembaruan **2026-11-29**. **Phase 1 stabil; belum competition-ready penuh.** Suite
gabungan **923 passed in 67.90s** (Python 3.14 lokal), bukan penjumlahan tes
paralel. CI hijau `b3ee40a` (run `46195023424`). Browser E2E Chromium offline
impor duplikat + buka kandidat terinvestigasi → review → ekspor PASS; smoke 12 rute ikut lulus. Migrasi fresh
ke `0006_tilik_official_ref_unique` terverifikasi 37 tabel. Review independen
commit `86cb036` selesai (RV-006); verifikasi ulang pada `0d4175f` menyatakan
F1–F6 `VERIFIED`. Review lanjutan snapshot Rintis/Lacak/Pantau/Operasi
menemukan atomisitas item, pause, kegagalan Pantau, dan relasi usang; semuanya
diperbaiki dengan regresi. Detail status dan residual ada di
[docs/STATUS-FITUR.md](docs/STATUS-FITUR.md).

## Posisi saat ini

- Backend FastAPI/SQLite dan frontend Vanilla JS dipertahankan; hardening tanpa
  rebuild.
- 13 modul utama tetap. Rintis, Lacak, Pantau, Mata, Operasi, dan Tilik adalah
  lapisan/modul pendukung, bukan bank kandidat kedua dan bukan modul utama ke-14.
- Rintis berjalan dari fixture lawful dengan provenance/checkpoint; sumber
  publik tetap terkunci sampai izin/lisensi diverifikasi.
- Lacak memisahkan relationship/risk/evidence score dan menampilkan Jaring hanya
  untuk relasi yang didukung sinyal.
- Alur kompetisi offline (impor duplikat + buka kandidat terinvestigasi → review → persetujuan → ekspor) PASS
  di browser; kemiripan/AI tidak mengubah status kandidat menjadi ilegal.
- Dedupe Tilik 100k turun 3,327 s → 0,296 s lewat proyeksi kolom; korelasi
  tetap 6,6 s. Profiling menempatkan `_matches`/`levenshtein` dan seed DB
  sebagai biaya utama, bukan dedupe.
- `frontend/app.js` dipecah ke `pages-ops.js` untuk halaman Rintis/Lacak/Pantau/
  Operasi; smoke browser dan E2E tetap lulus.
- Pantau mengelola kasus/watchlist/status/notifikasi/audit; pemeriksaan dipicu
  eksplisit atau siklus Operasi, bukan scheduler latar mandiri.
- Operasi menjalankan satu bank kandidat dari Rintis sampai Pantau, lalu
  mencatat kesiapan `sidik_tilik_lapor`; keputusan Sidik/kirim/laporan tetap
  manusia.
- Mata menganalisis struktur HTML; OCR piksel terkunci.
- Pusat AI mock/offline menyediakan routing per tugas, fallback, health,
  Playground, bandingkan, dan estimasi biaya. 9Router/DeepSeek/Ollama nyata
  belum diuji; budget per provider belum ditegakkan terpisah.
- Tilik tetap lapisan dedup/prioritas/antrean/pengiriman manual. Dedupe memakai
  query terindeks + proyeksi kolom; sidik konten disimpan setelah Sisir.
- Benchmark 100k: dedupe 0,300 s (sebelum 3,327 s), korelasi 6,695 s, 18.000
  pasangan, RSS peak 776,9 MB, DB 81,43 MB. Analisis Lacak memakai keyset batch
  2.000; RSS berasal dari proses seed+analisis, bukan hanya analisis. Dataset
  sintetis/tuned, bukan SLA.
- Ringkasan Kendali diagregasi SQL (121,6 ms pada 100k kandidat, run
  2026-11-28).

## Pending sebelum rilis

| Scope | Acceptance tersisa |
|---|---|
| ST-001 | Deployment proxy/HTTPS final; expiry/scope/timestamp masa depan sudah ditutup. |
| ST-002 | Breaker lintas host/NFS dan reset operasional; hard deadline child sudah diuji. |
| ST-003–ST-007 | Proxy/HTTPS deployment; filesystem TOCTOU bukti dan provider nyata tetap residual. |
| ST-008 | Heartbeat lintas host/NFS; efek luar DB setelah lease hilang. |
| P1 impor/AI | Continuity billing terhadap provider nyata; provider eksternal tidak diuji. Konkurensi impor sudah diuji. Ledger sudah ikut backup/restore. |
| P1 Nalar/UI/install | Release workflow saat tag dan upgrade drift; E2E UI impor duplikat → review → ekspor sudah PASS offline. |
| P9/rilis | Sisa Low (backfill izin, oracle F10, batas bind F6, F7/F9); verifikasi release workflow; commit/push; persetujuan akhir. |
| Sumber nyata | Integrasi Rintis publik, crawling investigasi, izin/ketentuan. |
| AI | Provider 9Router/DeepSeek/Ollama nyata, billing continuity, budget per provider. |
| Tilik | Pemecahan penuh `tilik.py` menjadi paket; race multi-host/PostgreSQL. |
| Infra | Dependency lock sudah berhash; release workflow saat tag dan heartbeat lintas host. |

## Rujukan

- [Status fitur](docs/STATUS-FITUR.md), [acceptance ST-001–ST-008 dan P1](AUDIT-IMPLEMENTASI.md), [hasil pengujian](HASIL-PENGUJIAN.md).
- [Rintis](docs/RINTIS.md), [Lacak](docs/LACAK.md), [Pantau](docs/PANTAU.md), [Operasi](docs/OPERASI.md), [9Router](docs/AI-9ROUTER.md).
- [Temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md), [otorisasi](docs/AUTHORIZATION.md).
- [Backup/restore](docs/BACKUP-RESTORE.md), [ledger koordinator](.agent/coordinator/COMPLETION.md).

Tidak ada izin tersirat untuk target nyata atau AI eksternal. Simulasi/fixture
tetap jalur validasi default; pengiriman laporan manual.
