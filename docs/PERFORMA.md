# Performa & Pengujian SiberTrace

## Prinsip

Setiap angka di sini **diukur dari eksekusi nyata** di lingkungan lokal yang
terkontrol. Tidak ada klaim "akurasi 95%" tanpa dataset dan perintah yang bisa
diulang. Semua metrik dapat dihitung ulang oleh penguji.

## Lingkungan uji

- Python 3.14, FastAPI, SQLAlchemy 2, SQLite, bs4, httpx (fixture), pytest.
- Dataset sintetis lokal: `sibertrace/data/fixtures/` (21 contoh evaluasi pada run di bawah).
- Command standar: `pytest -q` (unit/integrasi) dan `python -m sibertrace.bench` (benchmark klasifikasi).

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
- Durasi benchmark 0.62 detik, RAM peak 104.4 MB. Bukan P50/P95 pipeline,
  bukan load test 100 kandidat, bukan benchmark AI eksternal.
- Suite gabungan: 457 passed in 27.08s (run final 2026-11-28). Detail
  acceptance dan residual ada di `REMEDIATION.md`.

## Performa pipeline (target internal, bukan jaminan)

- 1 kandidat sintetis (fixture, AI off): <2 dtk CPU di laptop kelas konsumen.
- 100 kandidat: <5 menit CPU total, RAM peak <400 MB.
- Target 100 kandidat dan P50/P95 belum dibuktikan oleh run benchmark di atas.
