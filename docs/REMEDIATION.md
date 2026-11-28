# Remediasi dan Acceptance — SiberTrace v0.2

Tanggal **2026-11-29**. **Phase 1 stabil; rilis penuh belum.** [Hasil pengujian](../HASIL-PENGUJIAN.md): **681 passed in 37.02s** pada Python 3.14 lokal; CI hijau untuk `47b81f2` (run `46177682405`). Bukan penutupan seluruh scope.

Pembaruan Phase 1: dependency lock universal berhash + install bersih; hard deadline
fetch jaringan (child dibunuh pada `max_total_seconds + 1 dtk`); backup/restore
staging `.partial` + fsync + hard-link publish; penulis SQLite memakai
`BEGIN IMMEDIATE`; race impor/review multiproses dan kirim/tutup laporan diuji.
Browser E2E nyata di namespace jaringan offline: impor fixture → investigasi →
klaim → tiga transisi review → persetujuan → draf laporan → ekspor JSON PASS.
Izin mode nyata kini wajib `expires_at` belum lewat dan `scope` mode yang cocok;
timestamp izin masa depan ditolak. Provider AI nyata tetap tidak diuji.

| Scope | Bukti sebelum/sesudah | Perubahan tersedia | Acceptance tersisa |
|---|---|---|---|
| ST-001 | [RV-004](../.agent/reviews/RV-004.md), [tes mode](../sibertrace/tests/test_mode_lock.py) | Timestamp/jadwal, matriks profil, pencabutan, kill switch fail-closed; izin wajib `expires_at` belum lewat + `scope` mode; timestamp masa depan ditolak; summary menampilkan nilai rusak sebagai aktif. | Deployment proxy/HTTPS final belum diuji. |
| ST-002 | [RV-003](../.agent/reviews/RV-003.md), [tes breaker](../sibertrace/tests/test_network_breaker.py), [tes jaringan](../sibertrace/tests/test_network_limits.py) | Output dekompresi dibatasi sebelum append, rasio byte aktual, breaker SQLite atomik lintas worker + reset; semua fetch blocking lewat child dan dibunuh pada `max_total_seconds + 1 dtk`. | Breaker lintas host/NFS dan reset operasional belum. |
| ST-003 | [Matriks](AUTHORIZATION.md), [tes security](../sibertrace/tests/test_security_controls.py) | Auth/session, literal permission, unknown role tanpa grant; matriks negatif 63 route termasuk sesi kedaluwarsa; cookie Secure HTTPS. | Deployment final/proxy belum diuji. |
| ST-004 | [RV-001](../.agent/reviews/RV-001.md), [tes laporan](../sibertrace/tests/test_report_controls.py) | Hash konten tersimpan, path, invalidasi approval/ekspor; bukti berubah/missing mencabut persetujuan tanpa rewrite diam-diam. | Filesystem TOCTOU antara verifikasi dan baca akhir belum dibuktikan. |
| ST-005 | Tes laporan, [tes konkurensi](../sibertrace/tests/test_concurrency.py) | Approval/profil/claim hidup, larangan reopen terminal, timestamp; dua kirim bersamaan 200/409; kirim vs tutup konvergen konsisten tanpa partial send. | — |
| ST-006 | [Koordinator](../.agent/coordinator/COMPLETION.md), [tes pipeline](../sibertrace/tests/test_pipeline.py) | Guard sebelum konstruksi provider jaringan dan pembatas profil simulasi; E2E impor→review→ekspor berjalan offline dalam bwrap. | Provider nyata sengaja tidak diuji tanpa izin/kredensial. |
| ST-007 | Tes security, [E2E browser](../sibertrace/tests/browser_smoke.mjs) | Origin skema/host/port, malformed origin, header/CSP, DOM text-only; E2E login/delapan halaman/AI mock/kunci Tilik/impor/review/ekspor PASS; cookie HTTPS Secure. | Konfigurasi proxy deployment belum diuji. |
| ST-008 | [RV-002](../.agent/reviews/RV-002.md), [tes pipeline](../sibertrace/tests/test_pipeline.py), [tes konkurensi](../sibertrace/tests/test_concurrency.py) | UPDATE bersyarat owner/status, heartbeat file mtime, recovery tiap loop, finalisasi investigasi, reviewer fencing, impor/review multiproses satu pemenang. | Heartbeat lintas host/NFS belum; recovery memakai mtime lokal. |
| P1-IMPORT | [RV-005](../.agent/reviews/RV-005.md), [tes konkurensi](../sibertrace/tests/test_concurrency.py) | Savepoint per URL, validasi struktur/format/batas impor; empat proses impor URL sama menghasilkan tepat satu kandidat. | csv.reader tidak dijamin menolak NUL. |
| P1-AI | [Evidence](../sibertrace/tests/test_ai_evidence.py), [budget](../sibertrace/tests/test_ai_budget.py), [provider center](../sibertrace/tests/test_ai_provider_center.py) | Kutipan utuh/confidence/guard simulasi; reservasi penuh, batas provider dan ledger per profil; kunci Fernet, katalog mock, model aktif tanpa restart, gate egress; ledger ikut backup/restore. | Provider nyata (9Router/DeepSeek) dan billing continuity tidak diuji. |
| P1-BACKUP | [PR-001](../.agent/tasks/PR-001.md), [prosedur](BACKUP-RESTORE.md), [tes backup](../sibertrace/tests/test_backup.py) | Exclusive create, penolakan DB kosong/same-path, roundtrip, ledger AI sidecar; staging `.partial` + fsync + hard-link publish, kegagalan salin/publish rollback tanpa target parsial. | Kompatibilitas skema asing belum. |
| P1-NALAR | [Benchmark](../sibertrace/bench.py), [skala](../sibertrace/bench_scale.py) | Rerun final: P/R/F1 1.0, FPR/FNR 0, 0,82 s, RSS 111,1 MB; skala 100–100k terukur. | Dataset tuning, bukan pristine holdout atau validasi dunia nyata; P50/P95 pipeline belum. |
| P1-UI | [Audit modul](../AUDIT-IMPLEMENTASI.md), [Tilik](TILIK.md) | SPA inti/detail kandidat, halaman Tilik dan AI; 13 modul terjaga; alur kompetisi UI dapat diselesaikan reviewer. | Mata/Jaring tetap direncanakan, tidak dihitung selesai. |
| P1-INSTALL | [Ledger](../.agent/coordinator/COMPLETION.md), [environment](DEPENDENCY-ENVIRONMENT.md) | Wheel memuat frontend/alembic/fixture; `requirements.lock` universal berhash; clean venv install lock + editable tanpa resolve ulang; CI hijau `47b81f2` (test 3.11/3.13, browser, wheel); versi 0.2.0. | Release workflow baru teruji saat tag; upgrade drift belum. |

## Urutan penutupan

1. Koordinator menyatukan perubahan paralel dan mencatat suite aktual, tanpa menjumlahkan hitungan parsial.
2. Reviewer independen memeriksa delta terbaru beserta regresi; hipotesis tetap hipotesis sampai dibuktikan.
3. Tampilkan blocker heartbeat lintas host/NFS dan breaker lintas host secara eksplisit; jangan klaim tertutup.
4. Validasi instalasi/migrasi, browser dan benchmark; perbarui hasil hanya dari output final.
5. Inspeksi arsip allowlist, manifest/hash dan kebocoran data. Jangan sebut rilis selesai selama acceptance wajib pending.

Pemulihan mengikuti [BACKUP-RESTORE](BACKUP-RESTORE.md). Jangan restore ke DB aktif, menimpa bukti lama atau menghapus artefak audit agar tes hijau.
