# Progres — SiberTrace v0.2

Pembaruan **2026-11-29**. **Belum selesai; belum competition-ready.** Suite
snapshot ini **889 passed in 54.60s**, bukan penjumlahan tes paralel. Browser
smoke 12 rute PASS; wheel build dan migrasi fresh ke
`0006_tilik_official_ref_unique` lulus. Review independen commit `86cb036`
selesai; verifikasi ulang independen pada `0d4175f` menyatakan F1–F6
`VERIFIED`, tanpa regresi runtime baru. Detail status dan residual ada di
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
  query terindeks; sidik konten disimpan setelah Sisir.
- Benchmark 100k: dedupe 3,368 s, korelasi 6,647 s, 18.000 pasangan, RSS peak
  776,7 MB, DB 81,43 MB. Analisis Lacak memakai batch 2.000; RSS berasal dari
  proses seed+analisis, bukan hanya analisis. Dataset sintetis/tuned, bukan SLA.
- Ringkasan Kendali diagregasi SQL (121,6 ms pada 100k kandidat, run
  2026-11-28).

## Pending sebelum rilis

| Scope | Acceptance tersisa |
|---|---|
| P9/rilis | Sisa Low (backfill izin, oracle F10, batas bind F6, F7/F9); commit/push; persetujuan akhir. |
| Sumber nyata | Integrasi Rintis publik, crawling investigasi, izin/ketentuan. |
| AI | Provider 9Router/DeepSeek/Ollama nyata, billing continuity, budget per provider. |
| Tilik | Pemecahan penuh `tilik.py` menjadi paket; race multi-host/PostgreSQL. |
| UI | E2E penuh impor→review→ekspor; proxy/HTTPS deployment. |
| Infra | Dependency lock/fresh resolver, release workflow saat tag, heartbeat lintas host. |
| ST-001–ST-008 | Expiry/scope izin, strict timeout, race lintas sesi, sisa residual di audit. |

## Rujukan

- [Status fitur](docs/STATUS-FITUR.md), [acceptance ST-001–ST-008 dan P1](AUDIT-IMPLEMENTASI.md), [hasil pengujian](HASIL-PENGUJIAN.md).
- [Rintis](docs/RINTIS.md), [Lacak](docs/LACAK.md), [Pantau](docs/PANTAU.md), [Operasi](docs/OPERASI.md), [9Router](docs/AI-9ROUTER.md).
- [Temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md), [otorisasi](docs/AUTHORIZATION.md).
- [Backup/restore](docs/BACKUP-RESTORE.md), [ledger koordinator](.agent/coordinator/COMPLETION.md).

Tidak ada izin tersirat untuk target nyata atau AI eksternal. Simulasi/fixture
tetap jalur validasi default; pengiriman laporan manual.
