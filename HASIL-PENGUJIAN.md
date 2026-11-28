# Hasil Pengujian — SiberTrace v0.2

Pembaruan **2026-11-29**. Eksekusi gabungan terbaru: **681 passed in 37.02s** pada Python 3.14 lokal; CI hijau `47b81f2` (run `46177682405`) untuk test 3.11/3.13, browser, dan wheel. Eksekusi sandbox offline, source read-only, lingkungan allowlist. Ini hasil nyata suite saat ini, bukan penjumlahan laporan agent. Phase 1 stabil; seluruh gate rilis belum selesai.

Verifikasi tambahan:
- Phase 1: lock universal berhash + clean venv install tanpa resolve ulang; hard deadline child jaringan; backup staging/fsync/hard-link; `BEGIN IMMEDIATE` penulis SQLite; multiproses impor 4 worker tepat satu kandidat, review 2 proses satu pemenang, kirim laporan bersamaan 200/409, kirim vs tutup konsisten.
- E2E browser Chromium nyata dalam bwrap `--unshare-all`: impor fixture duplikat → detail investigasi/risk/evidence → klaim → tiga transisi review → persetujuan → draf laporan → ekspor JSON. Probe eksternal `NETWORK_BLOCKED`, loopback hidup; login, delapan halaman, AI mock, kunci Tilik, payload literal PASS.
- Tilik: 17 tes layanan + 2 tes simulator + 3 tes HTTP; total suite aktual 681 lulus. Cakupan: URL/normalisasi/kompetisi, SimHash, lintas anggota, laporan historis, bobot prioritas, klaim atomik dan dua sesi bersamaan, idempotensi, kirim ganda, status resmi tidak diketahui, API tidak berizin, impor resmi, penolakan baris tanpa status eksplisit, status resmi yang sudah diketahui tidak diturunkan, pemisahan simulasi, pencabutan persetujuan saat bukti berubah, cadangan yang tidak otomatis menyetujui review, dan penolakan simulator menulis DB yang sudah ada.
- Simulator Tilik offline `--n 120 --seed 7`: 162 URL diumpankan, 120 diterima, 42 ditolak Saring; verdict internal 80 unik + 40 kemiripan konten; 5 cadangan diambil; 35 kirim manual; 5 kirim ganda ditolak; 10 hasil resmi diimpor; 110 status resmi tetap belum diketahui; 2,02 s. Poin resmi tetap `None`.
- Browser Chromium nyata dalam namespace jaringan offline kini menjalankan E2E penuh impor→review→ekspor PASS, ditambah login, delapan halaman, AI mock, kunci Tilik, dan rendering payload HTML literal tanpa elemen/eksekusi. Runner `sibertrace/tests/run_browser_smoke.py` + `browser_smoke.mjs`, Node24 CDP tanpa dependency tambahan. Chromium `--no-sandbox` hanya di dalam bwrap terisolasi; run browser tidak memakai cap address-space karena kebutuhan virtual memory Chromium. Ini bukan bukti deployment proxy/HTTPS nyata.
- Review independen menemukan double-charge AI, investigasi batal tidak final setelah recovery, dan downgrade laporan terkirim merusak ekspor. Seluruhnya direproduksi gagal sebelum fix, lalu suite lulus. Usage baru ditandai `prompt_version=v1-reserved`; usage legacy tetap diperhitungkan.
- Versi package dan runtime konsisten `0.2.0`; regresi gagal sebelum perubahan metadata.
- Budget: spawn empat proses, dua belas reservasi; tepat tiga reservasi 30 diterima pada cap100. Profil berbeda memiliki ledger berbeda. Ledger ikut backup/restore sebagai sidecar; bentrok target ditolak sebelum DB ditulis dan ledger korup ditolak tanpa membuat target.
- Fencing kirim: expiry berubah setelah validasi direproduksi HTTP200 sebelum fix, kini409 tanpa perubahan kandidat/kirim.
- Resource ledger: koneksi SQLite sebelumnya tetap terbuka setelah reservasi; regresi gagal sebelum `contextlib.closing`, kini lulus.
- Packaging: regresi aset runtime gagal dahulu; wheel kini memuat frontend dan `alembic.ini`. Build offline dan smoke dari wheel tanpa bind source asli: migrasi/seed, health, HTML/JS PASS. `requirements.lock` universal berhash diuji di clean venv: install lock + editable tanpa resolve ulang, suite lulus; CI memasang lock yang sama.
- Benchmark ulang offline: TP11 FP0 TN10 FN0, precision/recall/F1=1.0, FPR/FNR=0; dedup1, rerun konsisten; 0.82s, RSS111.1MB, AI none. Batas dataset tuning tetap berlaku.
- AI provider center: 20 fungsi tes / 34 item lulus offline. CRUD provider OpenAI-compatible dan DeepSeek, kunci terenkripsi Fernet terpisah dari DB, katalog mock saat egress tertutup, impor model idempoten, model aktif tanpa restart, status nonaktif dihormati, fallback deterministik, serta test koneksi/discovery 401/403/404/429/timeout teredaksi. Kunci tersimpan yang tidak terbaca menghasilkan `kunci_tidak_terbaca`, bukan 500. Provider nyata (9Router/DeepSeek) tidak diuji tanpa kredensial/izin.
- Skala impor/API 100–100k kandidat (`python -m sibertrace.bench_scale`, proses terpisah per ukuran): impor 0,16/1,75/17,17/168,12 s; impor ulang 0,02/0,16/1,65/16,65 s; DB 0,50/1,64/11,53/112,78 MB; RSS peak 108,4/110,3/111,4/120,5 MB; `/api/kendali/summary` 9,6/10,3/20,4/121,6 ms; halaman kandidat 4,3/4,0/3,7/3,5 ms. Ringkasan Kendali diagregasi SQL; sebelum perbaikan 16.734 ms pada 100k.
- Startup dingin/panas (3 run, median): 1,62 s/118,0 MB dan 0,78 s/114,3 MB.
- CI GitHub Actions terverifikasi hijau 2026-11-29 (run `46177682405`, commit `47b81f2`): test 3.11/3.13, browser smoke, dan wheel lulus, install dari `requirements.lock`. Commit dokumentasi/ST-001 sesudahnya menunggu run berikut. Release workflow baru teruji saat tag.

## Bukti sebelum/sesudah

| Kontrol | Sebelum | Sesudah / batas |
|---|---|---|
| Backup/restore | Tiga regresi gagal; roundtrip sudah lulus; same-path tidak dijalankan sebelum guard karena risiko hang | [PR-001](.agent/tasks/PR-001.md), [RV-001](.agent/reviews/RV-001.md), [tes backup](sibertrace/tests/test_backup.py). Staging `.partial` + fsync + hard-link publish; kegagalan salin/publish rollback tanpa target parsial. Kompatibilitas skema asing belum. |
| Hash/path bukti | Hash potongan tersimpan dan prefix path memerlukan koreksi | RV-001, [tes pipeline](sibertrace/tests/test_pipeline.py). Bukti lama tidak otomatis ditulis ulang. |
| Cancel/lease worker | Hasil worker lama dapat menimpa keadaan baru pada skenario regresi | [RV-002](.agent/reviews/RV-002.md), tes pipeline: UPDATE bersyarat owner/lease/status; race review multiproses satu pemenang. |
| Dekompresi/deadline/breaker | Lima regresi awal dan empat rasio invalid gagal sebelum fix | [RV-003](.agent/reviews/RV-003.md), [tes jaringan](sibertrace/tests/test_network_limits.py), [tes breaker](sibertrace/tests/test_network_breaker.py). Fetch blocking lewat child dengan batas keras `max_total_seconds + 1 dtk`; breaker SQLite lintas proses. |
| Mode/izin | Sepuluh regresi gagal; kill switch true sudah lulus | [RV-004](.agent/reviews/RV-004.md), [tes mode](sibertrace/tests/test_mode_lock.py). Expiry, scope mode, dan timestamp masa depan kini ditolak fail-closed. |
| Impor/parser | Konflik IntegrityError injected dan malformed input direproduksi | [RV-005](.agent/reviews/RV-005.md), tes pipeline, [sources](sibertrace/tests/test_sources.py), [API](sibertrace/tests/test_api.py), [konkurensi](sibertrace/tests/test_concurrency.py). Empat proses impor URL sama menghasilkan satu kandidat. |
| Simulasi AI | Dua kasus konstruksi provider jaringan gagal sebelum guard | [Koordinator](.agent/coordinator/COMPLETION.md), `test_simulation_never_constructs_network_ai_provider` dalam tes pipeline. Guard sebelum konstruksi terverifikasi pada skenario ini. |
| Kutipan AI | Kosong, palsu dan prefix80+suffix palsu gagal sebelum fix | Koordinator, [tes evidence AI](sibertrace/tests/test_ai_evidence.py). Kutipan utuh dan confidence valid kini diperlukan. |
| Lifecycle laporan/bukti | Kandidat/status/profil/bukti invalid ditolak; anti-reopen, anti-downgrade sent | [Tes report controls](sibertrace/tests/test_report_controls.py): approval, claim, profil, ekspor/status, send fencing. Kirim vs kirim dan kirim vs tutup bersamaan diuji di [tes konkurensi](sibertrace/tests/test_concurrency.py). |
| CSRF/reviewer fencing | Origin canonical dan transisi reviewer bersyarat | [Tes security](sibertrace/tests/test_security_controls.py), [review fencing](sibertrace/tests/test_review_fencing.py), [E2E browser](sibertrace/tests/browser_smoke.mjs). E2E offline PASS; proxy deployment belum diuji. |
| Budget/provider AI | Reservasi thread+spawn, ledger per profil, double-charge fix | [Tes budget](sibertrace/tests/test_ai_budget.py), [provider](sibertrace/tests/test_ai_providers.py). Provider eksternal tidak diuji; continuity restore belum. |
| Heartbeat job | Job hidup tidak direbut; job basi requeue | Tes pipeline heartbeat live/stale dan claim multiproses. Heartbeat lintas host belum. |

RV-001 sampai RV-005 adalah review statis; angka suite historis di sana merupakan snapshot koordinator masing-masing. Keberadaan file tes bukan bukti seluruh tes terbaru dijalankan.

## Benchmark dan lingkungan

- [bench.py](sibertrace/bench.py), [tes benchmark](sibertrace/tests/test_benchmark.py), [PERFORMA](docs/PERFORMA.md) memakai fixture sintetis. Dataset/aturan telah dituning; bukan pristine dataset atau holdout independen.
- Angka lama precision 0.917, recall 1.000, 0.78 s dan 108.4 MB bukan hasil final audit ini. Run final: TP11 FP0 TN10 FN0, P/R/F1 1.0, FPR/FNR 0, dedup 1, 0.82 s, RSS 111.1 MB, AI none.
- Target nyata, crawling, AI eksternal Ollama/DeepSeek/Netra dan submit resmi sengaja tidak diuji. Fixture/mock tidak membuktikan keamanan layanan eksternal atau akurasi dunia nyata.
- TestClient/tes fungsi bukan E2E browser. Browser E2E Chromium dalam bwrap offline (login, delapan halaman, impor, investigasi, review, ekspor) PASS; bukan bukti deployment proxy/HTTPS nyata.

## Residual rilis yang masih terbuka

1. Breaker jaringan lintas host/NFS dan reset operasional.
2. Heartbeat lintas host/NFS (saat ini mtime lokal).
3. Deployment proxy/HTTPS final belum diuji.
4. Release workflow belum diuji saat tag; upgrade dependency drift belum.
5. Continuity billing ledger AI pada provider nyata (file ledger sudah ikut backup/restore).
6. Persetujuan rilis akhir dan merge ke `main`.

Tes hijau tidak menutup acceptance yang belum diimplementasi. Lihat [audit](AUDIT-IMPLEMENTASI.md), [temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md).
