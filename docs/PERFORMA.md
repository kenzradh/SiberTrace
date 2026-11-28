# Performa & Pengujian SiberTrace

## Prinsip

Setiap angka di sini **diukur dari eksekusi nyata** di lingkungan lokal yang
terkontrol. Tidak ada klaim "akurasi 95%" tanpa dataset dan perintah yang bisa
diulang. Semua metrik dapat dihitung ulang oleh penguji.

## Lingkungan uji

- Python 3.14, FastAPI, SQLAlchemy 2, SQLite, bs4, httpx (fixture), pytest.
- Dataset sintetis lokal: `sibertrace/data/fixtures/` (21 contoh evaluasi pada run di bawah).
- Command standar: `pytest -q`, `python -m sibertrace.bench` (klasifikasi),
  `python -m sibertrace.bench_scale` (impor/API 100–100k), dan runner browser
  `python sibertrace/tests/run_browser_smoke.py`.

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
- Suite gabungan: 659 passed in 36.18s (run final 2026-11-28, source read-only
  di sandbox offline). Detail acceptance dan residual ada di `REMEDIATION.md`.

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

## Performa pipeline (target internal, bukan jaminan)

- 1 kandidat sintetis (fixture, AI off): <2 dtk CPU di laptop kelas konsumen.
- 100 kandidat: <5 menit CPU total, RAM peak <400 MB.
- Target 100 kandidat dan P50/P95 belum dibuktikan oleh run benchmark di atas.
