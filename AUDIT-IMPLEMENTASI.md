# Audit Implementasi SiberTrace — v0.2

Pembaruan **2026-11-29**. **Audit dan rilis belum selesai.** Suite final snapshot ini: **889 passed in 54.60s** (JUnit, run aktual, Python 3.14 lokal). Review independen commit `86cb036` selesai (RV-006, tanpa Critical/High, enam Medium dan enam Low); enam Medium diperbaiki dan **diverifikasi ulang** reviewer independen pada `0d4175f` (F1–F6 `VERIFIED`, tanpa regresi runtime baru; sisa Low dicatat). Angka suite bukan penjumlahan laporan agent.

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
| P1-AI | Provider efektif, budget atomik, timeout, evidence refs | Validasi provider, kunci Fernet, katalog mock, model aktif tanpa restart, reservasi penuh durable (thread+spawn), grounding kutipan, double-charge fix, routing per tugas + fallback. Residual: continuity ledger restore; provider nyata (9Router/DeepSeek) OFF/tidak diuji; budget per provider belum ditegakkan. Lihat [AI-9ROUTER](docs/AI-9ROUTER.md). |
| P1-BACKUP | Backup/restore aman, invalid/corrupt, prosedur pemulihan | PR-001, tolak overwrite/DB kosong, roundtrip, sidecar ledger AI ikut dipulihkan tanpa overwrite. Bukan crash-safety penuh. |
| P1-UI | Detail kandidat terbaca, 13 modul terjaga, E2E | Detail kandidat, 12 halaman (termasuk Operasi/Rintis/Lacak/Pantau/Tilik/AI), login, impor, alur AI mock, kunci Tilik, dan DOM aman lulus browser smoke. E2E UI review/ekspor penuh belum. |
| P1-RINTIS | Penemuan domain lawful + provenance + checkpoint | Adapter fixture dan mirror lokal; path dibatasi `data_dir`; izin/lisensi wajib. Teruji offline. Integrasi sumber publik nyata **terkunci**. |
| P1-LACAK | Korelasi blokir resmi ↔ domain baru, skor terpisah, Jaring | SimHash/LSH, label, host, registrant, bukti; graph + review manusia. Teruji offline; relasi bukan bukti hukum. |
| P1-PANTAU | Kasus/watchlist/riwayat/status/jadwal/notifikasi/pause/arsip/audit | Teruji offline. Pemeriksaan dipicu eksplisit/Operasi, bukan scheduler latar mandiri; jaringan nyata tunduk izin. |
| P1-OPERASI | Satu bank, siklus Rintis→…→Pantau→serah terima | Teruji offline. Otomatis sampai Pantau; `sidik_tilik_lapor` hanya menghitung kesiapan, tidak menyetujui/mengirim/membuat laporan. |
| P1-BENCH | Dedupe dan korelasi diukur terpisah 100–100k | 100k: dedupe 3,368 s; korelasi 6,647 s; 18.000 pasangan; RSS 776,7 MB; DB 81,43 MB. Lacak memakai keyset batch 2.000; RSS termasuk seed. Dataset sintetis/tuned, bukan SLA. |
| P1-TILIK-SPLIT | Tilik tidak menjadi satu modul besar | `tilik.py`/`tilik_official.py` + modul terpisah untuk Rintis/Lacak/Pantau/Mata/Operasi. Pemecahan penuh `tilik.py` menjadi paket ditunda; alasan dan residual dicatat di [STATUS-FITUR](docs/STATUS-FITUR.md). |
| P1-INSTALL | Dependency lock, install dan migrasi fresh/upgrade | Wheel memuat frontend/alembic/fixture; smoke migrasi/seed/health/JS tanpa source asli PASS; versi 0.2.0. Lock registry dan fresh resolver belum. |
| RELEASE | Review independen, suite final, arsip allowlist dan manifest/hash | Review independen commit `86cb036` selesai (RV-006): tanpa Critical/High, enam Medium dan enam Low; verifikasi ulang independen pada `0d4175f` menyatakan F1–F6 `VERIFIED`. CI GitHub Actions commit `0d4175f` hijau ([run 46186595802](https://github.com/kenzradh/SiberTrace/actions/runs/46186595802): test 3.11/3.13, browser, wheel); release workflow baru teruji saat tag. Bukan competition-ready karena integrasi eksternal dan sisa Low. |

## Pemetaan 13 modul

| Modul | Implementasi / batas |
|---|---|
| Kendali | [api.py](sibertrace/api.py): statistik DB; kill switch rusak tampil aktif (fail-closed). |
| Jelajah | API dan [sources.py](sibertrace/sources.py): sumber/impor/kandidat; konflik injected bukan stress paralel. |
| Saring | [urls.py](sibertrace/urls.py), pipeline: dedupe kunci dan kemiripan. |
| Sisir | [ssrf.py](sibertrace/ssrf.py), pipeline: fixture/fetch guard; jaringan nyata tidak diuji. |
| Jejak | [pipeline.py](sibertrace/pipeline.py): fakta domain fixture, bukan intelijen domain nyata tervalidasi. |
| Nalar | [nalar.py](sibertrace/nalar.py), [ai.py](sibertrace/ai.py): AI opsional, bukan putusan hukum. |
| Mata | [mata.py](sibertrace/mata.py): struktur HTML, gambar/alt, palet, SimHash visual; OCR piksel terkunci. |
| Jaring | [lacak.py](sibertrace/lacak.py), frontend: graph relasi dengan ambang bukti; bukan relasi otomatis tanpa dukungan sinyal. |
| Sidik | [sidik.py](sibertrace/sidik.py): review manusia/claim/fencing; transisi bersyarat teruji. |
| Bukti | [integritas.py](sibertrace/integritas.py), pipeline: hash bukan autentisitas sumber. |
| Lapor | API draf/claim/ekspor/status; pengiriman manual, tanpa submit otomatis. |
| Tameng | [security.py](sibertrace/security.py), [mode_lock.py](sibertrace/mode_lock.py), middleware; batas proses lokal berlaku. |
| Rekam | [rekam.py](sibertrace/rekam.py): trigger append-only bukan proteksi dari pemilik file DB. |

## Bukti dan batas

[Ledger koordinator](.agent/coordinator/COMPLETION.md), [hasil pengujian](HASIL-PENGUJIAN.md), [status fitur](docs/STATUS-FITUR.md), [temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md), [otorisasi](docs/AUTHORIZATION.md), [backup/restore](docs/BACKUP-RESTORE.md), [9Router](docs/AI-9ROUTER.md).

Review statis bukan reproduksi runtime. RED/GREEN historis berlaku pada snapshot yang disebut, bukan seluruh perubahan terbaru. Validasi snapshot ini: **889 passed in 54.60s**, head migrasi `0006_tilik_official_ref_unique`, **37 tabel**, wheel build lulus. Target nyata dan AI eksternal sengaja tidak diuji. Angka performa lama tidak menutup acceptance v0.2.
