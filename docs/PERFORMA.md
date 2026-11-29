# Performa & Pengujian SiberTrace

## Prinsip

Setiap angka di sini **diukur dari eksekusi nyata** di lingkungan lokal yang
terkontrol. Tidak ada klaim "akurasi 95%" tanpa dataset dan perintah yang bisa
diulang. Semua metrik dapat dihitung ulang oleh penguji.

## Lingkungan uji

- Python 3.14, FastAPI, SQLAlchemy 2, SQLite, bs4, httpx (fixture), pytest.
- Dataset sintetis lokal: `sibertrace/data/fixtures/` (21 contoh evaluasi pada run di bawah).
- Command standar: `pytest -q`, `python -m sibertrace.bench` (klasifikasi),
  `python -m sibertrace.bench_scale` (impor/API 100–100k),
  `python -m sibertrace.bench_korelasi` (dedupe/korelasi terpisah), dan runner
  browser `python sibertrace/tests/run_browser_smoke.py`.

## Metrik yang diukur

| Metrik | Definisi | Alat |
|---|---|---|
| Precision | TP/(TP+FP) pada label `ilegal` | `sibertrace.bench` |
| Recall | TP/(TP+FN) | `sibertrace.bench` |
| F1 | 2PR/(P+R) | `sibertrace.bench` |
| False positive rate | FP/(FP+TN) | `sibertrace.bench` |
| False negative rate | FN/(FN+TP) | `sibertrace.bench` |
| Laju dedup | % entri duplikat terdeteksi dari himpunan duplikat diketahui | uji dedup |
| Waktu pemrosesan | total & P50/P95 per kandidat (pipeline) | `bench` (time) |
| CPU / RAM | `time` CPU + `resource.getrusage` RSS peak | `bench` |
| Token AI | `ai_analyses.token_in/out` (hanya jika AI aktif) | DB |
| Kelengkapan bukti | % kandidat `disetujui` yang punya snapshot+hash valid | uji Bukti |
| Konsistensi | rerun deterministik menghasilkan skor identik (AI off) | uji idempotensi |

## Cara membaca hasil

- **Precision lebih penting dari Recall** untuk kompetisi: entri yang ditolak
  (false positive) tidak memberi poin dan menguras waktu review.
- Target internal (bukan klaim): FPR rendah pada kategori `netral/konteks_non_komersial`.
- Jika satu kata kunci menghasilkan skor tinggi → gagal uji "satu kata kunci"; lihat penjelasan skor untuk memastikan multi-sinyal.

## Status hasil pengujian

Run 2026-11-28, `python -m sibertrace.bench`, sandbox offline, AI `none`.
Fixture pernah dipakai tuning; bukan held-out murni dan bukan estimasi akurasi dunia nyata.

### Hasil terakhir

- TP 11, FP 0, TN 10, FN 0; precision/recall/F1 1.0, FPR/FNR 0.0.
- Dedup rate 1.0; dedup internal dan konsistensi rerun lulus.
- Durasi benchmark 0,82 detik, RAM peak 111,1 MB. Bukan P50/P95 pipeline,
  bukan benchmark AI eksternal.
- Suite tree kerja: **998 passed** (2026-11-29, Python 3.14 lokal); CI tree kerja belum
  tersedia. Detail acceptance dan residual ada di `REMEDIATION.md`.

### Startup

Median 3 run, `uvicorn` sampai `/healthz` 200:

| Kondisi | Waktu | RSS setelah siap |
|---|---|---|
| DB baru (dingin) | 1,62 s | 118,0 MB |
| DB seed sudah ada (panas) | 0,78 s | 114,3 MB |

### Skala impor dan API

`python -m sibertrace.bench_scale`, parent menjalankan satu proses anak per
ukuran agar RSS terisolasi. Impor memakai `sources.import_urls` (simulasi),
API diukur lewat TestClient setelah login.

| Kandidat | Impor | Impor ulang (dedupe) | DB | RSS peak | `/api/kendali/summary` | Halaman kandidat 50 |
|---|---|---|---|---|---|---|
| 100 | 0,16 s | 0,02 s | 0,50 MB | 108,4 MB | 9,6 ms | 4,3 ms |
| 1.000 | 1,75 s | 0,16 s | 1,64 MB | 110,3 MB | 10,3 ms | 4,0 ms |
| 10.000 | 17,17 s | 1,65 s | 11,53 MB | 111,4 MB | 20,4 ms | 3,7 ms |
| 100.000 | 168,12 s | 16,65 s | 112,78 MB | 120,5 MB | 121,6 ms | 3,5 ms |

Catatan:

- Setiap kandidat kini membuat satu `TilikRecord` (dedupe/prioritas); ini
  menaikkan waktu impor dan ukuran DB dibanding baseline tanpa Tilik
  (100k: 129,97 s / 68,57 MB). Biaya disengaja untuk fitur kompetisi.
- `/api/kendali/summary` diagregasi SQL. Versi yang memuat seluruh rekaman ke
  Python sempat mencapai 16.734 ms pada 100k; versi ini 121,6 ms.
- Angka pada tabel adalah satu run nyata, bukan SLA. Mesin/IO berbeda dapat
  menggeser hasil.

### Dedupe Tilik dan korelasi Lacak

`python -m sibertrace.bench_korelasi` menjalankan satu proses dan DB baru per
ukuran. Dedupe dan korelasi diukur terpisah; 1% kandidat ditandai diblokir resmi,
sebagian kandidat baru sengaja memakai sidik konten/judul yang sama. Dataset
sintetis, bukan data nyata.

| Kandidat | Seed | Dedupe | Korelasi | Pasangan | RSS peak | DB |
|---|---|---|---|---|---|---|
| 100 | 0,04 s | 0,012 s | 0,012 s | 54 | 86,5 MB | <0,01 MB |
| 1.000 | 0,17 s | 0,014 s | 0,048 s | 180 | 93,8 MB | <0,01 MB |
| 10.000 | 1,77 s | 0,037 s | 0,515 s | 1.800 | 155,0 MB | 8,38 MB |
| 100.000 | 21,18 s | 0,300 s | 6,695 s | 18.000 | 776,9 MB | 81,43 MB |

Angka tabel adalah run setelah optimasi dedupe. Pada mesin yang sama, run
sebelum optimasi 100k mencatat dedupe 3,327 s dan korelasi 6,696 s; sesudahnya
dedupe 0,296 s dan korelasi 6,615 s. Dedupe kini memproyeksikan kolom yang
dibutuhkan, bukan memuat dua entitas ORM per rekaman. Korelasi tidak berubah
karena bottleneck-nya berbeda.

Catatan:

- RSS 100k di sini lebih tinggi dari `bench_scale` karena proses benchmark juga
  men-seed seluruh kandidat dan rekaman; angka itu bukan RSS analisis Lacak
  sendirian. Analisis penuh memakai keyset batch 2.000 kandidat, tetapi seed dan
  identity map SQLAlchemy tetap membuat peak proses tinggi.
- Dedupe memakai query SQL terindeks untuk URL persis, ternormalisasi, dan kunci
  kompetisi. Sidik konten disimpan setelah Sisir, sehingga tidak ada pemindaian
  teks berulang pada setiap pemeriksaan.
- Profiling 10k (cProfile, satu proses): korelasi 1,128 s dengan `_matches`
  0,624 s dan `levenshtein` 0,466 s dari 6.561 panggilan; dedupe 0,360 s.
  Setelah proyeksi kolom, dedupe 10k turun ke 0,037 s. Seed DB dan pencocokan
  label/konten tetap biaya utama, jadi Rust belum dijustifikasi oleh data ini.
- `frontend/app.js` dipecah menjadi `app.js` (inti, 1.016 baris) dan
  `pages-ops.js` (Rintis/Lacak/Pantau/Operasi, 344 baris) tanpa mengubah API.

## Performa pipeline (target internal, bukan jaminan)

- 1 kandidat sintetis (fixture, AI off): <2 dtk CPU di laptop kelas konsumen.
- 100 kandidat: <5 menit CPU total, RAM peak <400 MB.
- Target 100 kandidat dan P50/P95 belum dibuktikan oleh run benchmark di atas.
