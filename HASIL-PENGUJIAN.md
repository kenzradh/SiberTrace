# Hasil Pengujian — SiberTrace v0.2

Pembaruan **2026-11-29**. Suite gabungan Phase 1 + snapshot Rintis/Lacak/Pantau/Operasi:
**998 passed** (Python 3.14 lokal; run aktual, bukan penjumlahan laporan agent).
Review independen commit `86cb036` selesai (RV-006: tanpa Critical/High, enam Medium dan
enam Low); verifikasi ulang independen pada `0d4175f` menyatakan F1–F6 `VERIFIED`. Review
lanjutan snapshot Rintis/Lacak/Pantau/Operasi menemukan atomisitas item Rintis, pause,
kegagalan Pantau, dan relasi Lacak usang; semuanya diperbaiki dengan regresi. Semua angka
berasal dari eksekusi nyata; gate rilis penuh belum selesai.

## Verifikasi Phase 1

- Lock dependency universal berhash (`requirements.lock`); clean venv memasang lock + editable
  tanpa resolve ulang. CI memasang file yang sama.
- Fetch jaringan blocking lewat child dan dibunuh pada `max_total_seconds + 1 dtk`.
- Backup/restore memakai staging `.partial` + fsync + hard-link publish; kegagalan salin/publish
  rollback tanpa target parsial; ledger budget AI ikut sebagai sidecar.
- Penulis SQLite memakai `BEGIN IMMEDIATE`; `busy_timeout` 30 dtk.
- Konkurensi: empat proses impor URL sama menghasilkan tepat satu kandidat; dua proses review
  satu pemenang; kirim laporan bersamaan 200/409; kirim vs tutup konsisten tanpa partial send.
- Izin mode nyata wajib `expires_at` belum lewat dan `scope` mode target (atau `semua`);
  timestamp izin masa depan ditolak.
- Browser E2E Chromium: impor kandidat baru → pipeline → review → draf → ekspor PASS;
  login, 12 rute, AI provider mock, kunci Tilik, payload DOM literal PASS. Ini bukan bukti
  deployment proxy/HTTPS nyata.
- **Migrasi fresh:** mencapai `0010_rintis_run_heartbeat`; auth/migration regression lulus.
- **Wheel:** build + install terisolasi lulus; 105 entri memuat frontend, Alembic,
  migration `0010`, dan `sibertrace/ai_budget.py`. SHA-256:
  `14eb1bab92d966f85d99b62f01c2a9c9c34f1cb8c3ad37cf4e109c1d9ee5cf75`.
- **CI GitHub Actions:** commit `825ea93` hijau
  ([run 46221928879](https://github.com/kenzradh/SiberTrace/actions/runs/46221928879)).
  Job: pytest Python 3.11/3.13, browser smoke, wheel. Release workflow baru berjalan saat tag.

## Verifikasi Phase 2

- Rintis/Lacak/Pantau/Mata/Operasi: tes layanan/API lulus offline. Rintis memakai fixture
  sintetis; `public_mirror` menolak tanpa izin + verifikasi lisensi dan membatasi path ke
  `data_dir`. Tidak ada koneksi jaringan pada modul ini.
- Lacak memisahkan `relationship_score`, `risk_score`, dan `evidence_score`; verdict
  `terkait_kuat` mensyaratkan minimal dua kelompok sinyal independen, ambang bukti, dan data
  historis target. Relasi tetap bukan putusan hukum.
- Pantau menguji kasus/watchlist/jadwal/notifikasi/pause/arsip/audit. Pemeriksaan dipicu
  eksplisit atau lewat Operasi, bukan scheduler latar mandiri; mode nyata tunduk izin sumber,
  jaringan, dan kill switch.
- Operasi memakai satu bank kandidat yang sama. Siklus berhenti di serah terima manusia:
  `sidik_tilik_lapor` hanya menghitung kesiapan, tidak menyetujui, mengirim, atau membuat laporan.
- Migrasi fresh kini mencapai `0010_rintis_run_heartbeat`; migrasi `0005`→`0006`
  tetap diuji untuk kompatibilitas lineage PRIME.
- Audit Phase 2 menutup empat celah dengan regresi: item Rintis yang gagal menandai run
  `gagal` dan cursor dapat dilanjutkan; resume Rintis memakai klaim CAS sehingga dua
  pemanggil tidak memproses run yang sama; `run_due` Pantau mengklaim `next_check_at`
  secara atomik sebelum memeriksa; verdict Lacak yang berubah mereset review manusia dan
  menulis audit tanpa menyentuh review saat verdict tetap. Empat tes regresi baru lulus.

## Verifikasi Phase 3

| Kandidat | Seed | Dedupe | Korelasi | Pasangan | RSS peak | DB |
|---|---|---|---|---|---|---|
| 100 | 0,04 s | 0,012 s | 0,012 s | 54 | 86,5 MB | <0,01 MB |
| 1.000 | 0,17 s | 0,014 s | 0,048 s | 180 | 93,8 MB | <0,01 MB |
| 10.000 | 1,77 s | 0,037 s | 0,515 s | 1.800 | 155,0 MB | 8,38 MB |
| 100.000 | 21,18 s | 0,300 s | 6,695 s | 18.000 | 776,9 MB | 81,43 MB |

- Dedupe Tilik diprofilkan dan dioptimasi: query proyeksi kolom menggantikan
  pemuatan dua entitas ORM per rekaman. Benchmark 100k pada mesin yang sama:
  dedupe 3,327 s → 0,296 s; korelasi 6,696 s → 6,615 s (tidak berubah berarti).
  Run tabel lengkap 100–100k tercatat di [PERFORMA](docs/PERFORMA.md).
- Profiling 10k menunjukkan korelasi `_matches`/`levenshtein` dan seed DB
  sebagai biaya utama, bukan dedupe; Rust belum dijustifikasi.
- Frontend dipecah: `frontend/app.js` 1.360 → 1.016 baris, halaman operasi
  dipindah ke `frontend/pages-ops.js` (344 baris). Browser smoke 12 rute dan
  E2E impor duplikat + buka kandidat terinvestigasi → review → ekspor tetap PASS.

## Verifikasi Phase 5

- Alur kompetisi offline berjalan di Chromium: impor URL duplikat seed, buka
  kandidat seed yang sudah diinvestigasi (risk/evidence), klaim, review manusia,
  persetujuan, draf laporan, lalu ekspor JSON. Impor duplikat tidak memicu
  investigasi baru; smoke 12 rute tetap PASS.
- Ekspor/kirim laporan tetap terfence pada persetujuan manusia; tes laporan
  menolak ekspor/kirim sebelum approval dan setelah status terminal.
- Kemiripan konten Tilik hanya mengisi indikasi internal; tes baru memastikan
  status kandidat tidak berubah menjadi `terindikasi_ilegal`. Pipeline Nalar
  hanya memindahkan kandidat baru ke `menunggu_pemeriksaan`; status indikasi
  diisi reviewer. Label KPI UI menjadi "Indikasi (review)" dengan catatan batas
  klaim.
- Resume: data kompetisi nyata, aturan submit, dan pengiriman manual ke panitia
  belum diuji; tidak ada klaim kelayakan resmi.

## Verifikasi review independen

- Review `86cb036..efced6a` menemukan empat isu penting dan dua minor. Perbaikan:
  item Rintis kini satu transaksi (`start_pipeline(commit=False)`) sehingga
  cursor, cek, kandidat, dan job tidak terpisah; run yang dijeda menyimpan
  `candidate_ids` kumulatif; Pantau mengembalikan jadwal dan mencatat audit saat
  satu watch gagal tanpa menghentikan watch lain; relasi Lacak yang hilang atau
  turun di bawah ambang ditandai `tidak_terkait`, bukti dihapus, review manusia
  direset dengan audit; sidik konten rusak tidak lagi membuat pemeriksaan 500.
- Regresi baru: kegagalan setelah pipeline tidak meninggalkan item separuh,
  kegagalan setelah append tidak menyimpan ID kandidat hantu, pause→resume
  mempertahankan kandidat, watch gagal dicoba ulang tanpa menghentikan batch
  meski kompensasi gagal, relasi usang dibersihkan, sidik rusak aman. Suite
  Suite gabungan saat ini **998 passed**.
- Verifikasi ulang: migrasi fresh mencapai `0010`, wheel 105 entri dengan aset runtime,
  arsip 116 source/dokumen + manifest/testzip.
- Residual: klaim Rintis/Pantau masih diuji sekuensial, bukan thread/proses
  nyata; heartbeat lintas host belum diuji; data/sumber/provider nyata tetap
  terkunci. Stale run Rintis kini diuji pulih menjadi `gagal` lalu resume eksplisit.

## Verifikasi pendukung

- Tilik: layanan, simulator offline, dan HTTP. Cakupan: URL/normalisasi/kompetisi, SimHash,
  lintas anggota, laporan historis, bobot prioritas, klaim atomik dan dua sesi bersamaan,
  idempotensi, kirim ganda, status resmi tidak diketahui, API tidak berizin, impor resmi,
  penolakan baris tanpa status eksplisit, status resmi yang sudah diketahui tidak diturunkan,
  pemisahan simulasi, pencabutan persetujuan saat bukti berubah, cadangan yang tidak otomatis
  menyetujui review, dan penolakan simulator menulis DB yang sudah ada.
- Pusat AI: mock/offline lulus. Routing tugas dengan primary/fallback,
  health, katalog mock, impor model, Playground, bandingkan, estimasi biaya, kunci Fernet,
  model aktif tanpa restart, dan redaksi error. Provider nyata 9Router/DeepSeek/Ollama belum
  diuji; budget harian provider kini ditegakkan bersama budget global secara atomik.
- Budget: spawn empat proses, dua belas reservasi; tepat tiga reservasi 30 diterima pada cap
  100. Profil berbeda memakai ledger berbeda; ledger korup ditolak sebelum target ditulis.
- Fencing kirim: perubahan expiry setelah validasi menghasilkan 409 tanpa perubahan kandidat.
- Packaging: wheel build/install terisolasi; 105 entri memuat frontend, `alembic.ini`,
  fixture, migration `0010`, dan ledger budget. Smoke aplikasi dari wheel belum dijalankan.
- Benchmark offline: TP11 FP0 TN10 FN0, precision/recall/F1 1.0, FPR/FNR 0; dedup 1, rerun
  konsisten; 0,82 s, RSS 111,1 MB, AI none. Dataset tuning, bukan pristine holdout.
- Skala impor/API 100–100k kandidat: impor 0,16/1,75/17,17/168,12 s; impor ulang
  0,02/0,16/1,65/16,65 s; DB 0,50/1,64/11,53/112,78 MB; RSS peak 108,4/110,3/111,4/120,5 MB;
  `/api/kendali/summary` 9,6/10,3/20,4/121,6 ms; halaman kandidat 4,3/4,0/3,7/3,5 ms.
  Ringkasan Kendali diagregasi SQL; sebelum perbaikan 16.734 ms pada 100k.
- Benchmark korelasi terpisah dari dedupe tercatat di [PERFORMA](docs/PERFORMA.md); angka
  100k berasal dari snapshot Rintis/Lacak dan belum diukur ulang pada tree gabungan.
- Startup dingin/panas (3 run, median): 1,62 s/118,0 MB dan 0,78 s/114,3 MB.
- Arsip audit `dist/sibertrace-audit-v0.2.0.zip`: 116 source/dokumen, 117 entri
  termasuk manifest dan penanda snapshot; manifest SHA256 per file dan `testzip`
  terverifikasi; pemindaian pola kredensial tidak menemukan kecocokan.
- CI untuk tree kerja belum tersedia. Angka di atas berasal dari run lokal; tidak ada
  commit, push, merge, atau release.

## Bukti sebelum/sesudah

| Kontrol | Sebelum | Sesudah / batas |
|---|---|---|
| Backup/restore | Tiga regresi gagal; same-path berisiko hang | [PR-001](.agent/tasks/PR-001.md), [RV-001](.agent/reviews/RV-001.md), [tes backup](sibertrace/tests/test_backup.py). Staging `.partial` + fsync + hard-link publish; rollback tanpa target parsial. Kompatibilitas skema asing belum. |
| Hash/path bukti | Hash potongan tersimpan dan prefix path perlu koreksi | RV-001, [tes pipeline](sibertrace/tests/test_pipeline.py). Bukti lama tidak otomatis ditulis ulang. |
| Cancel/lease worker | Hasil worker lama dapat menimpa keadaan baru | [RV-002](.agent/reviews/RV-002.md), tes pipeline: UPDATE bersyarat owner/lease/status; race review multiproses satu pemenang. |
| Dekompresi/deadline/breaker | Lima regresi awal dan empat rasio invalid gagal | [RV-003](.agent/reviews/RV-003.md), [tes jaringan](sibertrace/tests/test_network_limits.py), [tes breaker](sibertrace/tests/test_network_breaker.py). Fetch blocking lewat child dengan batas keras; breaker SQLite lintas proses. |
| Mode/izin | Sepuluh regresi gagal | [RV-004](.agent/reviews/RV-004.md), [tes mode](sibertrace/tests/test_mode_lock.py). Expiry, scope mode, dan timestamp masa depan ditolak fail-closed. |
| Impor/parser | Konflik IntegrityError injected dan malformed input | [RV-005](.agent/reviews/RV-005.md), tes pipeline, [sources](sibertrace/tests/test_sources.py), [API](sibertrace/tests/test_api.py), [konkurensi](sibertrace/tests/test_concurrency.py). Empat proses impor URL sama menghasilkan satu kandidat. |
| Simulasi AI | Dua kasus konstruksi provider jaringan gagal sebelum guard | [Koordinator](.agent/coordinator/COMPLETION.md), `test_simulation_never_constructs_network_ai_provider`. Guard sebelum konstruksi terverifikasi. |
| Kutipan AI | Kosong, palsu dan prefix80+suffix palsu gagal | [tes evidence AI](sibertrace/tests/test_ai_evidence.py). Kutipan utuh dan confidence valid diperlukan. |
| Lifecycle laporan/bukti | Kandidat/status/profil/bukti invalid ditolak; anti-reopen, anti-downgrade sent | [Tes report controls](sibertrace/tests/test_report_controls.py), [tes konkurensi](sibertrace/tests/test_concurrency.py). Kirim vs kirim dan kirim vs tutup bersamaan diuji. |
| CSRF/reviewer fencing | Origin canonical dan transisi reviewer bersyarat | [Tes security](sibertrace/tests/test_security_controls.py), [review fencing](sibertrace/tests/test_review_fencing.py), [E2E browser](sibertrace/tests/browser_smoke.mjs). Proxy deployment belum diuji. |
| Budget/provider AI | Reservasi thread+spawn, ledger per profil, double-charge fix | [Tes budget](sibertrace/tests/test_ai_budget.py), [provider](sibertrace/tests/test_ai_providers.py), [provider center](sibertrace/tests/test_ai_provider_center.py). Provider eksternal tidak diuji. |
| Heartbeat job | Job hidup tidak direbut; job basi requeue | Tes pipeline heartbeat live/stale dan claim multiproses. Heartbeat lintas host belum. |
| Rintis/Lacak/Pantau | Modul baru pada snapshot gabungan | [tes Rintis/Lacak/Pantau](sibertrace/tests/test_rintis_lacak_pantau.py), [Mata/Operasi](sibertrace/tests/test_mata_operasi.py), [STATUS-FITUR](docs/STATUS-FITUR.md). Sumber publik nyata tetap terkunci. |

RV-001 sampai RV-005 adalah review statis pada snapshot historis. Keberadaan file tes bukan
bukti seluruh tes terbaru dijalankan tanpa hasil suite di atas.

## Residual rilis yang masih terbuka

1. Sisa Low: backfill izin `rintis_public` lama, oracle F10, batas bind F6, F7/F9.
2. Sumber publik Rintis, crawling nyata, provider AI 9Router/DeepSeek/Ollama,
   OCR, dan Netra tetap terkunci/belum diuji.
3. Batas bulanan provider masih konfigurasi saja; budget harian provider dan global
   sudah ditegakkan melalui reservasi atomik.
4. Pemecahan penuh `tilik.py` menjadi paket belum dilakukan.
5. Breaker jaringan dan heartbeat lintas host/NFS; reset operasional breaker.
6. Deployment proxy/HTTPS final belum diuji.
7. Release workflow baru teruji saat tag; upgrade dependency drift belum.
8. Continuity billing ledger AI pada provider nyata (file ledger sudah ikut backup/restore).
9. Persetujuan rilis akhir dan merge ke `main`.

Tes hijau tidak menutup acceptance yang sengaja terkunci. Lihat
[status fitur](docs/STATUS-FITUR.md), [audit](AUDIT-IMPLEMENTASI.md),
[temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md).
