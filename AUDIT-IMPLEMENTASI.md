# Audit Implementasi SiberTrace — v0.2

Pembaruan **2026-11-28**. **Audit dan rilis belum selesai.** Suite gabungan koordinator terbaru: **659 passed in 36.18s** (run aktual, bukan penjumlahan). Review independen batch selesai; residual rilis masih tercatat. Angka suite berasal dari run nyata 2026-11-28; bukan penjumlahan laporan agent.

Python/FastAPI, SQLite/Alembic dan frontend Vanilla JS dipertahankan tanpa rebuild. Workspace merupakan repositori Git; status commit/diff tidak diperiksa di sini. Klaim lama “bukan repositori git”, “26 tes final” dan “semua P0 selesai” dicabut.

## Ledger acceptance penuh

| ID | Acceptance | Status / residual |
|---|---|---|
| ST-001 | Profil/mode/izin fail-closed, pencabutan, kill switch konsisten | Matriks profil, timestamp, pencabutan, kill switch fail-closed (nilai rusak tampil aktif) berregresi. Residual: cakupan expiry/scope izin berjangka. |
| ST-002 | SSRF DNS/IP/redirect, byte/rasio, timeout, isolasi, breaker | Batas dekompresi/rasio/byte, redirect revalidasi, isolasi berregresi. Breaker DB-backed dibagi lintas worker (multiproses) dengan hitungan atomik. Deadline blocking langsung belum. |
| ST-003 | Seluruh endpoint RBAC, auth/session, matriks otorisasi | Matriks 169 tes mencakup 63 guarded route: anonim/expired/role-denied 401/403. Aksi allowed diuji terpisah; cookie Secure saat HTTPS. |
| ST-004 | Hash aktual; bukti berubah/hilang mencabut approval/ekspor | Hash konten tersimpan dan path absolut; invalidasi approval/ekspor berregresi; bukti lama tidak direhash. Filesystem race belum dibuktikan. |
| ST-005 | Satu laporan aktif, idempotensi/konkurensi, ekspor sah | Lifecycle, dedup, anti-reopen, anti-downgrade sent, send claim terfence. Residual: race lintas sesi penutupan belum diuji. |
| ST-006 | Simulasi tanpa jaringan/AI eksternal; isolasi profil nyata | Guard sebelum konstruksi provider, simulasi/tanpa izin memblokir; ledger budget terpisah per profil. |
| ST-007 | DOM aman, CSP/header, CSRF, cookie | Origin canonical, CSP/header, DOM text-only (browser smoke), cookie HTTPS Secure. Proxy deployment belum diuji. |
| ST-008 | Claim job/review atomik, lease/fencing, heartbeat/recovery | Claim UPDATE atomik (multiproses), reviewer fencing, heartbeat file mtime, recovery live/stale dan finalisasi investigasi berregresi. Heartbeat lintas host belum. |
| P1-IMPORT | Konflik impor mempertahankan baris sebelumnya; input invalid | Savepoint per URL, parser struktural/CSV strict, allowlist format, cap; RV-005 PASS statis. Writer simultan nyata belum diuji. |
| P1-NALAR | Evaluasi FP/FN dan batas dataset tuning | Rerun offline: TP11 FP0 TN10 FN0, P/R/F1 1.0, 0.82s, RSS 111.1MB. Dataset tuning, bukan pristine holdout. |
| P1-AI | Provider efektif, budget atomik, timeout, evidence refs | Validasi provider, kunci Fernet, katalog mock, model aktif tanpa restart, reservasi penuh durable (thread+spawn), grounding kutipan, double-charge fix. Residual: continuity ledger restore; provider nyata (9Router/DeepSeek) OFF/tidak diuji. |
| P1-BACKUP | Backup/restore aman, invalid/corrupt, prosedur pemulihan | PR-001, tolak overwrite/DB kosong, roundtrip, sidecar ledger AI ikut dipulihkan tanpa overwrite. Bukan crash-safety penuh. |
| P1-UI | Detail kandidat terbaca, 13 modul terjaga, E2E | Detail kandidat, 8 halaman (termasuk Tilik/AI), login, impor, alur AI mock dan DOM aman lulus browser smoke. E2E UI review/ekspor penuh belum; Mata/Jaring tetap rencana. |
| P1-INSTALL | Dependency lock, install dan migrasi fresh/upgrade | Wheel memuat frontend/alembic/fixture; smoke migrasi/seed/health/JS tanpa source asli PASS; versi 0.2.0. Lock registry dan fresh resolver belum. |
| RELEASE | Review independen, suite final, arsip allowlist dan manifest/hash | Review batch selesai; arsip sumber dibangun ke dist/ dengan manifest+testzip; CI GitHub Actions hijau 2026-11-28 (test 3.11/3.13, browser, wheel), release workflow baru teruji saat tag; belum competition-ready. |

## Pemetaan 13 modul

| Modul | Implementasi / batas |
|---|---|
| Kendali | [api.py](sibertrace/api.py): statistik DB; kill switch rusak tampil aktif (fail-closed). |
| Jelajah | API dan [sources.py](sibertrace/sources.py): sumber/impor/kandidat; konflik injected bukan stress paralel. |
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
