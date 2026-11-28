# Audit Implementasi SiberTrace — v0.2

Pembaruan **2026-11-29**. **Phase 1 stabil; audit dan rilis penuh belum selesai.** Suite terbaru: **681 passed in 37.02s** (run aktual Python 3.14, bukan penjumlahan). CI hijau `47b81f2` (run `46177682405`): test 3.11/3.13, browser, wheel. E2E browser impor→review→ekspor PASS dalam namespace jaringan offline. Residual rilis tetap tercatat.

Python/FastAPI, SQLite/Alembic dan frontend Vanilla JS dipertahankan tanpa rebuild. Workspace merupakan repositori Git; status commit/diff tidak diperiksa di sini. Klaim lama “bukan repositori git”, “26 tes final” dan “semua P0 selesai” dicabut.

## Ledger acceptance penuh

| ID | Acceptance | Status / residual |
|---|---|---|
| ST-001 | Profil/mode/izin fail-closed, pencabutan, kill switch konsisten | Matriks profil, timestamp, pencabutan, kill switch fail-closed; izin wajib expiry belum lewat + scope mode; timestamp masa depan ditolak. Residual: deployment proxy/HTTPS final. |
| ST-002 | SSRF DNS/IP/redirect, byte/rasio, timeout, isolasi, breaker | Batas dekompresi/rasio/byte, redirect revalidasi, isolasi berregresi. Breaker DB-backed lintas worker; fetch blocking dibunuh pada `max_total_seconds + 1 dtk`. Residual: breaker lintas host/NFS. |
| ST-003 | Seluruh endpoint RBAC, auth/session, matriks otorisasi | Matriks mencakup 63 guarded route: anonim/expired/role-denied 401/403. Aksi allowed diuji terpisah; cookie Secure saat HTTPS. Residual: deployment final/proxy. |
| ST-004 | Hash aktual; bukti berubah/hilang mencabut approval/ekspor | Hash konten tersimpan dan path absolut; invalidasi approval/ekspor berregresi; bukti lama tidak direhash. Residual: filesystem TOCTOU belum dibuktikan. |
| ST-005 | Satu laporan aktif, idempotensi/konkurensi, ekspor sah | Lifecycle, dedup, anti-reopen, anti-downgrade sent, send claim terfence; kirim vs kirim 200/409 dan kirim vs tutup konsisten tanpa partial send. |
| ST-006 | Simulasi tanpa jaringan/AI eksternal; isolasi profil nyata | Guard sebelum konstruksi provider, simulasi/tanpa izin memblokir; ledger budget terpisah per profil; E2E kompetisi offline PASS. Provider nyata sengaja tidak diuji. |
| ST-007 | DOM aman, CSP/header, CSRF, cookie | Origin canonical, CSP/header, DOM text-only; E2E browser offline dan cookie HTTPS Secure PASS. Residual: proxy deployment belum diuji. |
| ST-008 | Claim job/review atomik, lease/fencing, heartbeat/recovery | Claim UPDATE atomik (multiproses), reviewer fencing, heartbeat file mtime, recovery live/stale dan finalisasi investigasi berregresi. Heartbeat lintas host residual. |
| P1-IMPORT | Konflik impor mempertahankan baris sebelumnya; input invalid | Savepoint per URL, parser struktural/CSV strict, allowlist format, cap; empat proses impor URL sama menghasilkan satu kandidat. Residual: csv.reader dan NUL. |
| P1-NALAR | Evaluasi FP/FN dan batas dataset tuning | Rerun offline: TP11 FP0 TN10 FN0, P/R/F1 1.0, 0.82s, RSS 111.1MB. Dataset tuning, bukan pristine holdout. |
| P1-AI | Provider efektif, budget atomik, timeout, evidence refs | Validasi provider, kunci Fernet, katalog mock, model aktif tanpa restart, reservasi penuh durable (thread+spawn), grounding kutipan, double-charge fix. Residual: continuity ledger restore; provider nyata (9Router/DeepSeek) OFF/tidak diuji. |
| P1-BACKUP | Backup/restore aman, invalid/corrupt, prosedur pemulihan | PR-001, tolak overwrite/DB kosong, roundtrip, sidecar ledger AI; staging `.partial` + fsync + hard-link publish, kegagalan salin/publish rollback tanpa target parsial. Residual: skema asing. |
| P1-UI | Detail kandidat terbaca, 13 modul terjaga, E2E | Detail kandidat, 8 halaman, login, impor, review tiga transisi, persetujuan, draf laporan, ekspor JSON PASS di Chromium offline. Mata/Jaring tetap rencana. |
| P1-INSTALL | Dependency lock, install dan migrasi fresh/upgrade | Wheel memuat frontend/alembic/fixture; `requirements.lock` universal berhash; clean venv install lock + editable tanpa resolve ulang; versi 0.2.0. Residual: upgrade drift dan release workflow saat tag. |
| RELEASE | Review independen, suite final, arsip allowlist dan manifest/hash | Review batch selesai; arsip perlu dibangun ulang dari commit final; CI hijau `47b81f2`; release workflow baru teruji saat tag; belum competition-ready. |

## Pemetaan 13 modul

| Modul | Implementasi / batas |
|---|---|
| Kendali | [api.py](sibertrace/api.py): statistik DB; kill switch rusak tampil aktif (fail-closed). |
| Jelajah | API dan [sources.py](sibertrace/sources.py): sumber/impor/kandidat; impor multiproses diuji satu kandidat per URL. |
| Saring | [urls.py](sibertrace/urls.py), pipeline: dedupe kunci dan kemiripan. |
| Sisir | [ssrf.py](sibertrace/ssrf.py), pipeline: fixture/fetch guard; jaringan nyata tidak diuji. |
| Jejak | [pipeline.py](sibertrace/pipeline.py): fakta domain fixture, bukan intelijen domain nyata tervalidasi. |
| Nalar | [nalar.py](sibertrace/nalar.py), [ai.py](sibertrace/ai.py): AI opsional, bukan putusan hukum. |
| Mata | Dipertahankan dalam rancangan; OCR belum diimplementasi. |
| Jaring | Dipertahankan dalam rancangan; relasi domain belum diimplementasi. |
| Sidik | [sidik.py](sibertrace/sidik.py): review manusia/claim/fencing; transisi bersyarat teruji. |
| Bukti | [integritas.py](sibertrace/integritas.py), pipeline: hash bukan autentisitas sumber. |
| Lapor | API draf/claim/ekspor/status; pengiriman manual, tanpa submit otomatis. |
| Tameng | [security.py](sibertrace/security.py), [mode_lock.py](sibertrace/mode_lock.py), middleware; batas proses lokal berlaku. |
| Rekam | [rekam.py](sibertrace/rekam.py): trigger append-only bukan proteksi dari pemilik file DB. |

## Bukti dan batas

[Ledger koordinator](.agent/coordinator/COMPLETION.md), [hasil pengujian](HASIL-PENGUJIAN.md), [temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md), [otorisasi](docs/AUTHORIZATION.md), [backup/restore](docs/BACKUP-RESTORE.md).

Review statis bukan reproduksi runtime. RED/GREEN historis berlaku pada snapshot yang disebut, bukan seluruh perubahan terbaru. Jumlah tabel, head migrasi, drift dan hitungan tes final harus berasal dari validasi akhir. Target nyata dan AI eksternal sengaja tidak diuji. Angka performa lama tidak menutup acceptance v0.2.
