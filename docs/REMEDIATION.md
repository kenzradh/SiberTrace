# Remediasi dan Acceptance — SiberTrace v0.2

Tanggal **2026-11-29**. **Belum selesai.** [Hasil pengujian](../HASIL-PENGUJIAN.md): **889 passed in 54.60s** (snapshot ini); bukan penutupan seluruh scope. Status per fitur ada di [STATUS-FITUR](STATUS-FITUR.md). Verifikasi ulang reviewer independen pada `0d4175f` menyatakan F1–F6 `VERIFIED`; P8/P9 menjadi `Terverifikasi lokal`, sisa Low tetap dicatat.

Pembaruan setelah review independen: tiga bug integrasi direproduksi dan diperbaiki
(double-charge AI, finalisasi investigasi recovery batal, downgrade laporan terkirim).
Send memakai UPDATE claim/status terfence. Matriks negatif mencakup 63 endpoint.
Recovery berjalan tiap loop dan heartbeat file mtime mencegah job hidup direbut;
job basi di-requeue. Klaim job dan budget diuji empat proses spawn. Cookie HTTPS
Secure dan summary kill switch rusak punya regresi.
Browser smoke login/dua belas halaman/alur AI mock/kunci Tilik/impor/payload literal PASS; E2E UI penuh belum.
Build wheel dan smoke migrasi/seed/frontend tanpa source asli PASS; lock dan
resolver install bersih belum. Benchmark ulang tersedia di `PERFORMA.md`.
Ledger AI terpisah kini ikut backup/restore sebagai sidecar dengan guard no-overwrite;
belum ada uji continuity billing terhadap provider nyata. Pusat penyedia AI
(OpenAI-compatible/DeepSeek/9Router) teruji offline 33 tes: kunci Fernet, katalog mock,
model aktif tanpa restart, gate egress, routing/fallback, Playground, dan
bandingkan. Provider nyata tetap tidak diuji; budget per provider belum
ditegakkan terpisah. Tilik teruji 30 tes + 2 simulator + 3 HTTP untuk
dedup/prioritas/klaim/kirim manual/status resmi; ringkasan Kendali diagregasi SQL
(121,6 ms pada 100k). Rintis/Lacak/Pantau/Operasi teruji offline; sumber publik,
jaringan nyata dan OCR tetap terkunci.

| Scope | Bukti sebelum/sesudah | Perubahan tersedia | Acceptance tersisa |
|---|---|---|---|
| ST-001 | [RV-004](../.agent/reviews/RV-004.md) | Timestamp/jadwal, matriks profil, pencabutan, kill switch fail-closed. | Expiry/scope izin, timestamp masa depan, tampilan nilai rusak. |
| ST-002 | [RV-003](../.agent/reviews/RV-003.md), [tes breaker](../sibertrace/tests/test_network_breaker.py) | Output dekompresi dibatasi sebelum append, rasio byte aktual, deadline kooperatif, breaker SQLite atomik lintas worker + reset. | Hard deadline operasi blocking; breaker lintas host/NFS belum. Jalur isolated masih batas total+5 detik. |
| ST-003 | [Matriks](AUTHORIZATION.md), [tes security](../sibertrace/tests/test_security_controls.py) | Auth/session, literal permission, unknown role tanpa grant. | Uji negatif seluruh endpoint, expiry/logout dan deployment final. |
| ST-004 | [RV-001](../.agent/reviews/RV-001.md), [tes laporan](../sibertrace/tests/test_report_controls.py) | Hash konten tersimpan, path, invalidasi approval/ekspor. | Review independen dan kebijakan bukti lama/hilang; jangan rewrite diam-diam. Filesystem race belum dibuktikan. |
| ST-005 | Tes laporan | Approval/profil/claim hidup, larangan reopen terminal, timestamp. | Review akhir, idempotensi dan race writer simultan; cek partial send/unique claim. |
| ST-006 | [Koordinator](../.agent/coordinator/COMPLETION.md), [tes pipeline](../sibertrace/tests/test_pipeline.py) | Guard sebelum konstruksi provider jaringan dan pembatas profil simulasi. | Matriks seluruh jalur simulasi/impor/ekspor dan review final, tetap offline. |
| ST-007 | Tes security | Origin skema/host/port, malformed origin, header/CSP dan fix DOM inti. | E2E browser, output tidak tepercaya, cookie HTTPS dan konfigurasi proxy. |
| ST-008 | [RV-002](../.agent/reviews/RV-002.md), [tes pipeline](../sibertrace/tests/test_pipeline.py) | UPDATE bersyarat owner/status, heartbeat file mtime, recovery tiap loop, finalisasi investigasi, reviewer fencing, claim multiproses. | Heartbeat lintas host/NFS belum; recovery memakai mtime lokal. |
| P1-IMPORT | [RV-005](../.agent/reviews/RV-005.md) | Savepoint per URL, validasi struktur/format/batas impor. | Klasifikasi constraint failure dan writer simultan; csv.reader tidak dijamin menolak NUL. |
| P1-AI | [Evidence](../sibertrace/tests/test_ai_evidence.py), [budget](../sibertrace/tests/test_ai_budget.py), [provider center](../sibertrace/tests/test_ai_provider_center.py) | Kutipan utuh/confidence/guard simulasi; reservasi penuh, batas provider dan ledger per profil; kunci Fernet, katalog mock, model aktif tanpa restart, gate egress; routing/fallback, Playground/bandingkan, estimasi biaya; ledger ikut backup/restore. | Provider nyata (9Router/DeepSeek/Ollama) dan billing continuity tidak diuji; budget per provider belum menjadi penegak terpisah. |
| P1-BACKUP | [PR-001](../.agent/tasks/PR-001.md), [prosedur](BACKUP-RESTORE.md) | Exclusive create, penolakan DB kosong/same-path, roundtrip, ledger AI sidecar ikut backup/restore. | File parsial/crash-safety penuh dan kompatibilitas skema asing belum. |
| P1-NALAR | [Benchmark](../sibertrace/bench.py), [skala](../sibertrace/bench_scale.py) | Rerun final: P/R/F1 1.0, FPR/FNR 0, 0,82 s, RSS 111,1 MB; skala 100–100k terukur. | Dataset tuning, bukan pristine holdout atau validasi dunia nyata; P50/P95 pipeline belum. |
| P1-UI | [Audit modul](../AUDIT-IMPLEMENTASI.md), [Tilik](TILIK.md) | SPA inti/detail kandidat, 12 halaman termasuk Operasi/Rintis/Lacak/Pantau/Tilik/AI; 13 modul terjaga; Mata/Jaring terimplementasi. | E2E UI impor→review→ekspor penuh belum; OCR tetap terkunci. |
| P1-INSTALL | [Ledger](../.agent/coordinator/COMPLETION.md), [environment](DEPENDENCY-ENVIRONMENT.md) | Wheel memuat frontend/alembic/fixture; smoke migrasi/seed/health/JS PASS; CI hijau 2026-11-29 commit `0d4175f` (test 3.11/3.13, browser, wheel), release workflow baru teruji saat tag; versi 0.2.0. | Lock registry portable, fresh pip resolver, Python minimum, upgrade drift dan verifikasi release workflow belum. |

## Urutan penutupan

1. Koordinator menyatukan perubahan paralel dan mencatat suite aktual, tanpa menjumlahkan hitungan parsial.
2. Reviewer independen memeriksa delta terbaru beserta regresi; hipotesis tetap hipotesis sampai dibuktikan.
3. Selesaikan acceptance offline; tampilkan blocker strict timeout dan heartbeat lintas host secara eksplisit.
4. Validasi instalasi/migrasi, browser dan benchmark; perbarui hasil hanya dari output final.
5. Inspeksi arsip allowlist, manifest/hash dan kebocoran data. Jangan sebut rilis selesai selama acceptance wajib pending.

Pemulihan mengikuti [BACKUP-RESTORE](BACKUP-RESTORE.md). Jangan restore ke DB aktif, menimpa bukti lama atau menghapus artefak audit agar tes hijau.
