# Lacak — korelasi dan Jaring

Lacak menghubungkan kandidat baru dengan rekaman yang **sudah diblokir resmi**
di bank kandidat. Tujuannya menemukan jaringan yang didukung bukti, bukan
menebak relasi dari satu kemiripan.

## Sinyal

Setiap pasangan menyimpan sinyal yang benar-benar cocok:

- kemiripan konten (SimHash, ambang jarak),
- varian judul setelah penghapusan label,
- host/registrable domain,
- registrant yang tersedia dari fakta domain,
- rujukan bukti yang sama.

Satu sinyal tidak cukup untuk verdict `terkait_kuat`. Tiga skor dipisah dan
disimpan bersama penjelasan:

| Skor | Arti |
|---|---|
| `relationship_score` | kekuatan hubungan antar-entitas |
| `risk_score` | risiko kandidat dari klasifikasi/fakta |
| `evidence_score` | kelengkapan dan kualitas bukti |

Verdict minimal: `perlu_review` atau `terkait_kuat`; skor bukan putusan hukum.

## Jaring

`GET /api/lacak/graph` mengembalikan node kandidat + node `diblokir_resmi` dan
edge hanya untuk relasi yang lolos ambang `min_evidence`/`min_relationship`.
Frontend menggambar SVG dari data ini; label/data dirender sebagai teks, bukan
HTML. Relasi tanpa bukti tidak ditampilkan.

## Review manusia

`POST /api/lacak/relations/{id}/review` menerima `belum_direview`,
`dikonfirmasi`, atau `ditolak`. Keputusan dan analisis dicatat di Rekam. Lacak
tidak mengubah status Tilik atau status resmi secara otomatis.

## API

| Route | Permission |
|---|---|
| `GET /api/lacak/ringkasan`, `/relations`, `/graph` | `lacak:read` |
| `POST /api/lacak/analisis`, `/relations/{id}/review` | `lacak:write` |

`analisis` menerima `candidate_ids` (maksimal 10.000) dan
`min_relationship` 0..1. Tanpa `candidate_ids`, analisis memakai keyset batch
**2.000 kandidat** (`LACAK_BATCH_SIZE`) agar bank 100k tidak diproses dalam satu
daftar. Profil domain yang diblokir tetap dimuat sekali sebagai sisi pembanding.

Analisis ulang mereset `review_status` ke `belum_direview` bila sinyal atau
verdict berubah. Relasi yang tidak lagi dihasilkan pada analisis penuh ditandai
`tidak_terkait`, skor/bukti dibersihkan, dan tidak tampil di Jaring; relasi tidak
dihapus agar riwayat tetap dapat diaudit. Penandaan ini idempoten: analisis
penuh berikutnya tidak menulis ulang `updated_at` atau menambah audit
`relasi_usang` untuk relasi yang sudah kanonik usang.

## Tes dan batas

`test_rintis_lacak_pantau.py` menguji korelasi blokir resmi → kandidat baru,
pemisahan skor, simpan relasi, graph, dan review. Benchmark terpisah ada di
`sibertrace/bench_korelasi.py` (lihat `HASIL-PENGUJIAN.md`).

Batas: kualitas registrant bergantung fakta domain yang tersedia; relasi bukan
bukti hukum. Korelasi lintas instalasi/panitia tidak dilakukan.
