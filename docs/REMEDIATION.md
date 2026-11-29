# Remediasi dan Acceptance — SiberTrace v0.2

Tanggal **2026-11-29**. **Phase 1 stabil; rilis penuh belum.** [Hasil pengujian](../HASIL-PENGUJIAN.md): **923 passed in 76.29s** pada Python 3.14 lokal (tree gabungan Phase 1 + Rintis/Lacak/Pantau/Operasi); CI final hijau `825ea93` (run `46221928879`). Bukan penutupan seluruh scope; review independen commit `86cb036` selesai (RV-006) dan F1–F6 `VERIFIED` pada `0d4175f`; review lanjutan snapshot Rintis/Lacak/Pantau/Operasi juga diperbaiki dengan regresi. Sisa Low tetap dicatat.

Pembaruan Phase 1: dependency lock universal berhash + install bersih; hard deadline
fetch jaringan (child dibunuh pada `max_total_seconds + 1 dtk`); backup/restore
staging `.partial` + fsync + hard-link publish; penulis SQLite memakai
`BEGIN IMMEDIATE`; race impor/review multiproses dan kirim/tutup laporan diuji.
Browser E2E nyata di namespace jaringan offline: impor URL duplikat, buka
kandidat seed yang sudah diinvestigasi, klaim, tiga transisi review, persetujuan,
draf laporan, ekspor JSON PASS. Impor duplikat tidak memicu investigasi baru.
Izin mode nyata wajib `expires_at` belum lewat dan `scope` mode yang cocok;
timestamp izin masa depan ditolak. Provider AI nyata tetap tidak diuji.

Pembaruan Phase 2: Rintis, Lacak, Pantau, Mata, dan Operasi diintegrasikan dari
snapshot `main`. Migrasi fresh mencapai `0006_tilik_official_ref_unique` dengan
37 tabel. Rintis memakai fixture/mirror lokal dengan izin dan batas path; Lacak
memisahkan tiga skor dan tidak menghasilkan putusan hukum; Pantau hanya
menjadwalkan pipeline yang tunduk izin; Operasi berhenti di serah terima manusia.

| Scope | Bukti sebelum/sesudah | Perubahan tersedia | Acceptance tersisa |
|---|---|---|---|
| ST-001 | [RV-004](../.agent/reviews/RV-004.md), [tes mode](../sibertrace/tests/test_mode_lock.py) | Timestamp/jadwal, matriks profil, pencabutan, kill switch fail-closed; izin wajib `expires_at` belum lewat + `scope` mode; timestamp masa depan ditolak; summary menampilkan nilai rusak sebagai aktif. | Deployment proxy/HTTPS final belum diuji. |
| ST-002 | [RV-003](../.agent/reviews/RV-003.md), [tes breaker](../sibertrace/tests/test_network_breaker.py), [tes jaringan](../sibertrace/tests/test_network_limits.py) | Output dekompresi dibatasi sebelum append, rasio byte aktual, breaker SQLite atomik lintas worker + reset; semua fetch blocking lewat child dan dibunuh pada `max_total_seconds + 1 dtk`. | Breaker lintas host/NFS dan reset operasional belum. |
| ST-003 | [Matriks](AUTHORIZATION.md), [tes security](../sibertrace/tests/test_security_controls.py) | Auth/session, literal permission, unknown role tanpa grant; matriks negatif 98 route dan 240 kombinasi role-ditolak termasuk sesi kedaluwarsa; cookie Secure HTTPS. | Deployment final/proxy belum diuji. |
| ST-004 | [RV-001](../.agent/reviews/RV-001.md), [tes laporan](../sibertrace/tests/test_report_controls.py) | Hash konten tersimpan, path, invalidasi approval/ekspor; bukti berubah/missing mencabut persetujuan tanpa rewrite diam-diam. | Filesystem TOCTOU antara verifikasi dan baca akhir belum dibuktikan. |
| ST-005 | Tes laporan, [tes konkurensi](../sibertrace/tests/test_concurrency.py) | Approval/profil/claim hidup, larangan reopen terminal, timestamp; dua kirim bersamaan 200/409; kirim vs tutup konvergen konsisten tanpa partial send. | — |
| ST-006 | [Koordinator](../.agent/coordinator/COMPLETION.md), [tes pipeline](../sibertrace/tests/test_pipeline.py) | Guard sebelum konstruksi provider jaringan dan pembatas profil simulasi; E2E impor duplikat → review → ekspor berjalan offline dalam bwrap. | Provider nyata sengaja tidak diuji tanpa izin/kredensial. |
| ST-007 | Tes security, [E2E browser](../sibertrace/tests/browser_smoke.mjs) | Origin skema/host/port, malformed origin, header/CSP, DOM text-only; E2E login/12 rute/AI mock/kunci Tilik/impor/review/ekspor PASS; cookie HTTPS Secure. | Konfigurasi proxy deployment belum diuji. |
| ST-008 | [RV-002](../.agent/reviews/RV-002.md), [tes pipeline](../sibertrace/tests/test_pipeline.py), [tes konkurensi](../sibertrace/tests/test_concurrency.py) | UPDATE bersyarat owner/status, heartbeat file mtime, recovery tiap loop, finalisasi investigasi, reviewer fencing, impor/review multiproses satu pemenang. | Heartbeat lintas host/NFS belum; recovery memakai mtime lokal. |
| P1-IMPORT | [RV-005](../.agent/reviews/RV-005.md), [tes konkurensi](../sibertrace/tests/test_concurrency.py) | Savepoint per URL, validasi struktur/format/batas impor; empat proses impor URL sama menghasilkan tepat satu kandidat. | csv.reader tidak dijamin menolak NUL. |
| P1-AI | [Evidence](../sibertrace/tests/test_ai_evidence.py), [budget](../sibertrace/tests/test_ai_budget.py), [provider center](../sibertrace/tests/test_ai_provider_center.py) | Kutipan utuh/confidence/guard simulasi; reservasi penuh, batas provider dan ledger per profil; kunci Fernet, katalog mock, model aktif tanpa restart, gate egress; routing/fallback, Playground/bandingkan, estimasi biaya; ledger ikut backup/restore. | Provider nyata (9Router/DeepSeek/Ollama) dan billing continuity tidak diuji; budget per provider belum menjadi penegak terpisah. |
| P1-BACKUP | [PR-001](../.agent/tasks/PR-001.md), [prosedur](BACKUP-RESTORE.md), [tes backup](../sibertrace/tests/test_backup.py) | Exclusive create, penolakan DB kosong/same-path, roundtrip, ledger AI sidecar; staging `.partial` + fsync + hard-link publish, kegagalan salin/publish rollback tanpa target parsial. | Kompatibilitas skema asing belum. |
| P1-NALAR | [Benchmark](../sibertrace/bench.py), [skala](../sibertrace/bench_scale.py) | Rerun final: P/R/F1 1.0, FPR/FNR 0, 0,82 s, RSS 111,1 MB; skala 100–100k terukur. | Dataset tuning, bukan pristine holdout atau validasi dunia nyata; P50/P95 pipeline belum. |
| P1-UI | [Audit modul](../AUDIT-IMPLEMENTASI.md), [Tilik](TILIK.md) | SPA inti/detail kandidat, 12 halaman termasuk Operasi/Rintis/Lacak/Pantau/Tilik/AI; 13 modul terjaga; E2E impor duplikat + buka kandidat terinvestigasi → review → ekspor PASS offline. | OCR dan Mata/Jaring lanjutan tetap terkunci. |
| P1-RINTIS | [tes Rintis](../sibertrace/tests/test_rintis_lacak_pantau.py), [dokumen](RINTIS.md) | Adapter fixture dan mirror lokal; path dibatasi `data_dir`; izin + verifikasi lisensi wajib; checkpoint/cursor dan provenance; item gagal menandai run `gagal` + cursor; resume CAS satu pemenang; item satu transaksi dengan pipeline; pause menyimpan `candidate_ids` kumulatif; ID kandidat yang di-rollback tidak tertinggal di metadata. | Integrasi sumber publik nyata terkunci; recovery proses yang mati saat run `berjalan` dan klaim thread/proses nyata belum diuji. |
| P1-LACAK | [tes Lacak](../sibertrace/tests/test_rintis_lacak_pantau.py), [dokumen](LACAK.md) | Korelasi host/label/title/konten/visual/registran; tiga skor terpisah; Jaring hanya relasi berbukti; review manusia; siklus analisis memakai keyset batch 2.000; verdict/sinyal berubah mereset review + audit; relasi hilang/turun ambang menjadi `tidak_terkait`, bukti dihapus, review direset dengan audit; penandaan usang idempoten agar analisis penuh berulang tidak menumbuhkan audit. | Relasi bukan bukti hukum; akurasi dunia nyata belum diukur. |
| P1-PANTAU | [tes Pantau](../sibertrace/tests/test_rintis_lacak_pantau.py), [dokumen](PANTAU.md) | Kasus/watchlist/status/jadwal/notifikasi/pause/arsip/audit; klaim atomik `next_check_at` sebelum periksa; watch gagal mengembalikan jadwal + audit tanpa menghentikan watch lain meski kompensasi gagal; host-only mengikat kandidat yang muncul kemudian; mode nyata tunduk izin sumber, jaringan, kill switch. | Scheduler latar mandiri tidak ada; `run_due` lintas host dan klaim thread/proses nyata belum diuji. |
| P1-OPERASI | [tes Operasi](../sibertrace/tests/test_mata_operasi.py), [dokumen](OPERASI.md) | Satu bank kandidat; siklus Rintis→…→Pantau; `sidik_tilik_lapor` hanya menghitung kesiapan, tidak menyetujui/mengirim/membuat laporan. | Orkestrasi multi-host belum. |
| P1-BENCH | [Benchmark korelasi](../sibertrace/bench_korelasi.py) | Dedupe dan korelasi diukur terpisah pada 100–100k; angka di [PERFORMA](PERFORMA.md). | Dataset sintetis/tuned, bukan SLA. |
| P1-TILIK-SPLIT | [STATUS-FITUR](STATUS-FITUR.md) | `tilik.py`/`tilik_official.py` dipisah dari modul Rintis/Lacak/Pantau/Mata/Operasi. | Pemecahan penuh `tilik.py` menjadi paket ditunda. |
| P1-INSTALL | [Ledger](../.agent/coordinator/COMPLETION.md), [environment](DEPENDENCY-ENVIRONMENT.md) | Wheel memuat frontend/alembic/fixture; `requirements.lock` universal berhash; clean venv install lock + editable tanpa resolve ulang; migrasi fresh/upgrade 0006 (37 tabel); CI final hijau `825ea93`; versi 0.2.0. | Release workflow baru teruji saat tag; upgrade drift belum. |
| RELEASE | [Hasil](../HASIL-PENGUJIAN.md), [status](STATUS-FITUR.md) | Suite gabungan 923 lulus; arsip 116 source/dokumen + manifest/testzip terverifikasi, tanpa pola kredensial; CI `825ea93` hijau. | Sisa Low RV-006 (backfill izin, oracle F10, batas bind F6, F7/F9), verifikasi release workflow, commit/push, persetujuan akhir. |

## Urutan penutupan

1. Koordinator menyatukan perubahan paralel dan mencatat suite aktual, tanpa menjumlahkan hitungan parsial.
2. Reviewer independen memeriksa delta Rintis/Lacak/Pantau/Operasi beserta regresi; hipotesis tetap hipotesis sampai dibuktikan.
3. Tampilkan blocker heartbeat lintas host/NFS dan breaker lintas host secara eksplisit; jangan klaim tertutup.
4. Validasi instalasi/migrasi, browser dan benchmark; perbarui hasil hanya dari output final.
5. Inspeksi arsip allowlist, manifest/hash dan kebocoran data. Jangan sebut rilis selesai selama acceptance wajib pending.

Pemulihan mengikuti [BACKUP-RESTORE](BACKUP-RESTORE.md). Jangan restore ke DB aktif, menimpa bukti lama atau menghapus artefak audit agar tes hijau.
