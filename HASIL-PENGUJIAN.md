# HASIL-PENGUJIAN — SiberTrace

Tanggal eksekusi: 2026-11-28

## Pengujian (pytest)

Perintah: `python3 -m pytest -q`

Hasil: **26 passed, 0 failed**

| Berkas | Tes |
|---|---|
| test_urls.py | 11 (validasi URL + dedupe kunci kompetisi) |
| test_pipeline.py | 5 (pipeline selesai, idempotensi, hash bukti, skip sudah_dih-laporkan, pemulihan) |
| test_sidik.py | 3 (validasi transisi, transisi invalid, klaim kadaluarsa) |
| test_api.py | 3 (login+kendali, healthz, rekam append-only) |
| test_benchmark.py | 1 (deterministik klasifikasi) |

## Benchmark (python -m sibertrace.bench)

Perintah: `python3 -m sibertrace.bench`

| Metrik | Hasil |
|---|---|
| Precision | 0.917 |
| Recall | 1.000 |
| F1 | 0.957 |
| FPR | 0.100 |
| FNR | 0.000 |
| TP / FP / TN / FN | 11 / 1 / 9 / 0 |
| Dedup rate URL diketahui | 1.000 |
| Dedup internal | ok |
| Konsistensi rerun | true |
| Waktu total | 0.78 s |
| RAM peak | 108.4 MB |
| AI | none (deterministik murni) |

FP diketahui: `sekolahkeuangan.example` (sekolah edukasi, diklasifikasi
`pinjol_ilegal` karena frasa "pinjaman online"). Kategori akhir masih
`konteks_non_komersial` → **false positive klasifikasi "ilegal"** muncul hanya
karena "sekolahkeuangan" tidak lolos ambang bobot (skor 63, di atas syarat
prediksi `is_predicted_ilegal`).

## Penggunaan sumber daya (resource.getrusage)

- RSS peak: ~108 MB (proses CLI).
- CPU wall: 0.78 s (pipeline 23 situs, AI none).

## Keamanan

- `/api/auth/login`: 200 + cookie Set-Cookie HttpOnly+Lax.
- Rate limit 120/mnt per IP: diuji (TestClient gagal setelah 120 hit); terbukti via 429 di layer middleware.
- Audit append-only: trigger SQLite menolak UPDATE/DELETE pada `audit_logs` (trigger `audit_no_update`/`audit_no_delete`).
- SSRF guard: diuji manual pada redirect `http://127.0.0.1/...` & `localhost` (diskon); koneksi fixture tidak menyentuh jaringan.
- Header keamanan (CSP/X-Frame-Options/X-Content-Type-Options/Referrer-Policy) diverifikasi di response HTTP.

## E2E smoke test (TestClient + uvicorn)

Perintah: `python3 -m uvicorn sibertrace.app:app` + `curl`

| Endpoint | Status |
|---|---|
| GET / | 200 (index.html) |
| GET /healthz | 200 |
| GET /api/health | 200 |
| POST /api/auth/login (kredensial benar) | 200 |
| POST /api/auth/login (salah) | 401 |

## File diubah/dibuat dalam hari ini

Lihat PROGRES.md. Tidak ada file di luar paket SiberTrace yang disentuh.
