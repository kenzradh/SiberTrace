# Rintis — penemuan domain lawful

Rintis menemukan **domain baru** dari sumber yang sah, mencatat provenance, dan
memasukkan kandidat ke bank kandidat yang sama. Rintis bukan modul Tilik; Tilik
tetap menjadi lapisan deduplikasi/antrean.

## Batas sumber

- `fixture_domain` (default): hanya membaca `sibertrace/data/fixtures/domain_sources.json`.
  Tidak ada jaringan. Data sintetis ditandai simulasi.
- `public_mirror`: adapter lokal untuk pantulan publik yang sudah diunduh operator.
  **Terkunci** sampai admin mencatat izin, verifikasi, dan lisensi. Path dibatasi
  ke `data_dir`; default `data_dir/rintis_mirror.json`, atau `params.path` di
  dalam `data_dir`. Tanpa izin, run ditolak. `fixture_domain` hanya untuk profil
  simulasi.
- Tidak ada crawling situs judi, endpoint panitia, atau akun peserta lain.
- Provider AI tidak dipakai untuk mengarang domain.

## Alur

1. Adapter menghasilkan `seed` (host + sumber + referensi + lisensi + tanggal).
2. Host dinormalisasi dan divalidasi. Domain internal/private ditolak.
3. Host yang sudah pernah diterima dicatat sebagai `duplikat`, bukan dihapus.
4. Kandidat baru masuk melalui `import_urls`, sehingga Saring/Sisir/Nalar/Bukti
   dan Tilik memakai bank yang sama.
5. Setiap pemeriksaan disimpan di riwayat dengan sumber dan referensi.

## Checkpoint dan jeda

`POST /api/rintis/run` menerima `params.offset`, `params.max`, `queue`, dan
`resume_run_id`. Cursor absolut disimpan di run. `POST /api/rintis/runs/{id}/jeda`
menyimpan checkpoint; run `dijeda`/`gagal` dapat dilanjutkan. Operasi memakai
offset/max untuk siklus berikutnya tanpa mengulang seluruh sumber.

## Izin sumber

`POST /api/rintis/sumber/{slug}/izin` (admin) menyimpan
`{allowed, verified, license, catatan}`. `allowed=true` mensyaratkan
`verified=true` dan lisensi tidak kosong. Izin juga mengaktifkan baris `Source`
`rintis_public` dan mengisi tanggal periksa ketentuan, sehingga run berikutnya
tidak tertahan `enabled=false`. Izin dicatat di Rekam.

Kegagalan impor per URL diteruskan apa adanya: `dibuat` dihitung diterima,
`duplikat` hanya bila kandidat memang sudah ada, sedangkan `invalid` dan
`kuota_tercapai` dihitung ditolak dengan alasan sebenarnya.

## API

| Route | Permission |
|---|---|
| `GET /api/rintis/ringkasan`, `/adapters`, `/domains`, `/runs`, `/riwayat` | `rintis:read` |
| `POST /api/rintis/run`, `/runs/{id}/jeda` | `rintis:write` |
| `POST /api/rintis/sumber/{slug}/izin` | `settings:write` |

## Tes dan batas

`test_rintis_lacak_pantau.py` menguji penemuan fixture, provenance, duplikat,
penolakan path di luar izin, adaptor terkunci, izin yang membuka Source +
`public_mirror` lokal, dan kuota yang dilaporkan ditolak. `test_mata_operasi.py`
menguji Rintis di dalam siklus Operasi.

Batas: integrasi sumber publik nyata belum diuji dan tetap terkunci sampai
izin/ketentuan diverifikasi. Tanggal registrasi hanya diisi bila sumber
menyediakannya; Rintis tidak menebak.
