# Pantau — kasus, watchlist, jadwal

Pantau mengelola kasus dan target yang perlu diperiksa ulang. Pemeriksaan
menjalankan pipeline/bank kandidat yang sama; Pantau tidak mengambil jaringan
sendiri di luar izin sumber.

## Objek

- **Kasus**: judul, deskripsi, prioritas 1–3, status `terbuka`/`dijeda`/`diarsipkan`.
  Arsip tidak dapat dibuka kembali.
- **Pantauan**: kandidat atau host, interval 1–720 jam, alasan, status
  `aktif`/`dijeda`/`diarsipkan`, `next_check_at`, baseline status blokir resmi.
- **Pemeriksaan**: mode, status, hasil, error, perubahan status blokir.
- **Notifikasi**: level, judul, pesan, status `baru`/`dibaca`.

## Sumber dan mode

- Mode `simulasi` default: pemeriksaan lokal, tanpa jaringan.
- Mode nyata: butuh izin sumber dan jaringan/kill switch terbuka. Tanpa itu,
  pemeriksaan dicatat `terkunci` dan notifikasi dibuat.
- Pemeriksaan kandidat nyata menjadwalkan pipeline yang sama (Sisir ulang),
  bukan fetch terpisah.
- Perubahan `official_block_status` dibanding baseline menghasilkan notifikasi.

## Siklus

`POST /api/pantau/jalankan` memeriksa target yang jatuh tempo; default 50,
`limit` 1..500. Tidak ada scheduler latar mandiri: pemeriksaan dipicu eksplisit
oleh endpoint itu atau oleh siklus Operasi. `next_check_at` disimpan setelah
setiap pemeriksaan. Pause/resume/arsip dan baca notifikasi dicatat audit.

## API

| Route | Permission |
|---|---|
| `GET /api/pantau/ringkasan`, `/kasus`, `/pantauan`, `/pantauan/{id}`, `/notifikasi` | `pantau:read` |
| `POST /api/pantau/kasus`, `/kasus/{id}/status`, `/pantauan`, `/pantauan/{id}/status`, `/jalankan`, `/notifikasi/{id}/baca` | `pantau:manage` |

## Tes dan batas

`test_rintis_lacak_pantau.py` menguji pembuatan kasus/pantauan, penolakan
duplikat, pause/resume/arsip, fallback status blokir dari Tilik, notifikasi,
dan penolakan target ganda.

Pemantauan host-only mengikat kandidat yang sudah ada pada host tersebut saat
dibuat atau saat pemeriksaan berikutnya. Bila belum ada kandidat, status
`belum_ada` dicatat, bukan klaim “target hilang”.

Batas: pemeriksaan nyata tetap bergantung izin/ketentuan; baseline blokir hanya
sekuat data resmi yang diimpor. Pause tidak menghentikan job pipeline yang
sudah berjalan.
