# Hasil Pengujian — SiberTrace v0.2

Pembaruan **2026-11-29**. Semua angka di bawah berasal dari eksekusi nyata pada
snapshot ini, bukan penjumlahan laporan agent. Review independen commit
`86cb036` selesai: tanpa Critical/High, enam Medium dan enam Low. Verifikasi
ulang independen pada `0d4175f` menyatakan F1–F6 `VERIFIED` tanpa regresi
runtime baru; sisa Low dicatat di [status fitur](docs/STATUS-FITUR.md).

## Suite dan verifikasi lokal

- **Suite penuh: 889 passed, 0 failed, 0 skipped, 54,598 s** (JUnit, Python
  3.14.10 lokal). Per bandingan: sebelumnya 672 passed; penambahan mencakup
  Rintis/Lacak/Pantau (4), Mata/Operasi (2), benchmark korelasi (1), routing AI,
  Playground/bandingkan, fallback pipeline, dan perluasan matriks otorisasi.
- **Browser Chromium headless: PASS** untuk login, **12 rute** (`/`, `/operasi`,
  `/rintis`, `/lacak`, `/pantau`, `/jelajah`, `/sidik`, `/bukti`, `/lapor`,
  `/tilik`, `/ai`, `/rekam`), alur provider AI mock, kunci Tilik, dan payload
  HTML literal tanpa eksekusi. Chromium `--no-sandbox` hanya di lingkungan uji
  terisolasi.
- **Wheel:** `pip wheel . --no-deps` berhasil. Wheel memuat `frontend/`,
  `sibertrace/alembic.ini`, fixture `domain_sources.json`, dan modul baru
  Rintis/Lacak/Pantau/Mata/Operasi.
- **Migrasi fresh:** `alembic upgrade head` mencapai
  `0006_tilik_official_ref_unique`, **37 tabel**, termasuk 11 tabel baru
  Rintis/Lacak/Pantau/Operasi.
- **CI GitHub Actions:** commit `0d4175f` hijau
  ([run 46186595802](https://github.com/kenzradh/SiberTrace/actions/runs/46186595802)).
  Job: pytest Python 3.11/3.13, browser smoke, wheel. Release workflow baru
  berjalan saat tag.

## Benchmark dedupe dan korelasi

`python -m sibertrace.bench_korelasi`, satu proses dan DB baru per ukuran;
dedupe dan korelasi diukur terpisah. Dataset sintetis, bukan data nyata/SLA.

| Kandidat | Seed | Dedupe | Korelasi | Pasangan | RSS peak | DB |
|---|---|---|---|---|---|---|
| 100 | 0,06 s | 0,019 s | 0,018 s | 54 | 86,4 MB | <0,01 MB |
| 1.000 | 0,17 s | 0,028 s | 0,047 s | 180 | 93,7 MB | <0,01 MB |
| 10.000 | 1,76 s | 0,286 s | 0,531 s | 1.800 | 154,9 MB | 8,38 MB |
| 100.000 | 21,58 s | 3,368 s | 6,647 s | 18.000 | 776,7 MB | 81,43 MB |

`check_duplicates()` memakai query SQL terindeks untuk URL persis,
ternormalisasi, dan kunci kompetisi. Sidik konten disimpan setelah Sisir agar
teks tidak dipindai berulang. Rust belum dipertimbangkan karena profiling belum
menunjukkan dedupe sebagai bottleneck utama; korelasi dan seed masih lebih
besar.

## Benchmark lain

- Klasifikasi offline: TP11 FP0 TN10 FN0, precision/recall/F1 1.0, FPR/FNR 0;
  dedup 1; rerun konsisten; 0,82 s, RSS 111,1 MB, AI `none`. Fixture pernah
  dituning, bukan holdout independen.
- Skala impor/API 100–100k (`python -m sibertrace.bench_scale`, run
  2026-11-28): impor 0,16/1,75/17,17/168,12 s; impor ulang
  0,02/0,16/1,65/16,65 s; DB 0,50/1,64/11,53/112,78 MB; RSS peak
  108,4/110,3/111,4/120,5 MB; `/api/kendali/summary`
  9,6/10,3/20,4/121,6 ms; halaman kandidat 4,3/4,0/3,7/3,5 ms.
- Startup dingin/panas (3 run, median): 1,62 s/118,0 MB dan 0,78 s/114,3 MB.
- Simulator Tilik offline `--n 120 --seed 7`: 162 URL diumpankan, 120 diterima,
  42 ditolak Saring; 80 unik + 40 kemiripan konten; 5 cadangan; 35 kirim
  manual; 5 kirim ganda ditolak; 10 hasil resmi diimpor; 110 status resmi tetap
  belum diketahui; 1,63 s. Poin resmi tetap `None`.

## Fitur baru

- **Rintis:** adapter fixture menghasilkan domain baru + provenance; duplikat
  dicatat, bukan dihapus; path di luar izin ditolak; `public_mirror` terkunci
  tanpa izin/lisensi. Operasi memakai cursor absolut agar siklus tidak
  mengulang seluruh sumber.
- **Lacak:** korelasi blokir resmi → kandidat baru memakai SimHash/LSH, varian
  judul, host, registrant, dan bukti. Skor relationship/risk/evidence dipisah;
  graph Jaring hanya menampilkan relasi yang lolos ambang; review manusia
  dicatat.
- **Pantau:** kasus/watchlist/riwayat/status blokir/notifikasi/pause/resume/
  arsip/audit. Pemeriksaan dipicu eksplisit atau siklus Operasi; tidak ada
  scheduler latar mandiri. Mode nyata tanpa izin dicatat `terkunci`.
- **Mata:** analisis snapshot HTML lokal (judul, heading, gambar/alt, palet,
  SimHash visual), idempoten. OCR piksel tetap terkunci.
- **Operasi:** satu bank kandidat, siklus Rintis→Impor→Saring/Sisir/Nalar/
  Jejak/Bukti→Mata→Lacak/Jaring→Pantau. Tahap `sidik_tilik_lapor` hanya
  menghitung kesiapan; tidak menyetujui, mengirim, atau membuat laporan.
- **Pusat AI:** 33 tes terkumpul; mock/offline lulus. Routing 4 tugas dengan
  primary/fallback, health, katalog mock, impor model, Playground, bandingkan,
  dan estimasi biaya katalog. Provider nyata 9Router/DeepSeek/Ollama belum
  diuji; budget per provider disimpan tetapi belum menjadi penegak terpisah.
- **Tilik:** 30 tes + 2 simulator + 3 HTTP. Optimasi dedupe dan sidik konten
  tidak mengubah status resmi/aturan persetujuan.

## Bukti sebelum/sesudah

| Kontrol | Sebelum | Sesudah / batas |
|---|---|---|
| Backup/restore | Tiga regresi gagal; roundtrip sudah lulus; same-path tidak dijalankan sebelum guard karena risiko hang | [PR-001](.agent/tasks/PR-001.md), [RV-001](.agent/reviews/RV-001.md), [tes backup](sibertrace/tests/test_backup.py). Bukan crash-safety penuh. |
| Hash/path bukti | Hash potongan tersimpan dan prefix path memerlukan koreksi | RV-001, [tes pipeline](sibertrace/tests/test_pipeline.py). Bukti lama tidak otomatis ditulis ulang. |
| Cancel/lease worker | Hasil worker lama dapat menimpa keadaan baru pada skenario regresi | [RV-002](.agent/reviews/RV-002.md), tes pipeline: UPDATE bersyarat owner/lease/status. Interleaving deterministik, bukan stress multi-proses. |
| Dekompresi/deadline/breaker | Lima regresi awal dan empat rasio invalid gagal sebelum fix | [RV-003](.agent/reviews/RV-003.md), [tes jaringan](sibertrace/tests/test_network_limits.py), [tes breaker](sibertrace/tests/test_network_breaker.py). Deadline kooperatif, bukan hard wall-clock; breaker SQLite lintas proses. |
| Mode/izin | Sepuluh regresi gagal; kill switch true sudah lulus | [RV-004](.agent/reviews/RV-004.md), [tes mode](sibertrace/tests/test_mode_lock.py). Expiry/scope izin masih terbuka. |
| Impor/parser | Konflik IntegrityError injected dan malformed input direproduksi | [RV-005](.agent/reviews/RV-005.md), tes pipeline, [sources](sibertrace/tests/test_sources.py), [API](sibertrace/tests/test_api.py). Bukan writer simultan. |
| Simulasi AI | Dua kasus konstruksi provider jaringan gagal sebelum guard | [Koordinator](.agent/coordinator/COMPLETION.md), `test_simulation_never_constructs_network_ai_provider`. Guard sebelum konstruksi terverifikasi pada skenario ini. |
| Kutipan AI | Kosong, palsu dan prefix80+suffix palsu gagal sebelum fix | [tes evidence AI](sibertrace/tests/test_ai_evidence.py). Kutipan utuh dan confidence valid kini diperlukan. |
| Lifecycle laporan/bukti | Kandidat/status/profil/bukti invalid ditolak; anti-reopen, anti-downgrade sent | [Tes report controls](sibertrace/tests/test_report_controls.py): approval, claim, profil, ekspor/status, send fencing. Race lintas sesi penutupan belum diuji. |
| CSRF/reviewer fencing | Origin canonical dan transisi reviewer bersyarat | [Tes security](sibertrace/tests/test_security_controls.py), [review fencing](sibertrace/tests/test_review_fencing.py). Proxy deployment belum diuji. |
| Budget/provider AI | Reservasi thread+spawn, ledger per profil, double-charge fix | [Tes budget](sibertrace/tests/test_ai_budget.py), [provider](sibertrace/tests/test_ai_providers.py), [provider center](sibertrace/tests/test_ai_provider_center.py). Provider eksternal tidak diuji; continuity restore belum. |
| Heartbeat job | Job hidup tidak direbut; job basi requeue | Tes pipeline heartbeat live/stale dan claim multiproses. Heartbeat lintas host belum. |

RV-001 sampai RV-005 adalah review statis pada snapshot historis. Keberadaan
file tes bukan bukti seluruh tes terbaru dijalankan tanpa hasil suite di atas.

## Residual rilis yang masih terbuka

1. Sisa Low: backfill izin `rintis_public` lama, oracle F10, batas bind F6, F7/F9.
2. Sumber publik Rintis, crawling nyata, provider AI 9Router/DeepSeek/Ollama,
   OCR, dan Netra tetap terkunci/belum diuji.
3. Budget per provider belum ditegakkan terpisah dari anggaran global.
4. Pemecahan penuh `tilik.py` menjadi paket belum dilakukan.
5. E2E UI penuh impor→review→ekspor; browser smoke belum E2E penuh.
6. Strict timeout blocking; breaker/heartbeat lintas host/NFS.
7. Dependency lock registry, fresh pip resolver, dan release workflow saat tag.
8. Commit/push dan persetujuan rilis akhir.

Tes hijau tidak menutup acceptance yang sengaja terkunci. Lihat
[status fitur](docs/STATUS-FITUR.md), [audit](AUDIT-IMPLEMENTASI.md),
[temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md).
