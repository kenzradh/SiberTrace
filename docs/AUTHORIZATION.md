# Otorisasi — SiberTrace v0.2

Tanggal **2026-11-29**. Matriks menyalin literal [ROLE_PERMS](../sibertrace/models.py), bukan interpretasi nama role. Cocokkan ulang perubahan paralel pada validasi final.

## Permission literal

`Ya` berarti grant eksplisit. Admin memakai `*`, termasuk permission baru; role tak dikenal mendapat himpunan kosong melalui `_perms_for`.

| Permission | admin | analyst | reviewer | operator |
|---|---|---|---|---|
| `kendali:read` | * | Ya | Ya | Ya |
| `jelajah:read` | * | Ya | Ya | Ya |
| `jelajah:write` | * | Ya | Tidak | Tidak |
| `pipeline:run` | * | Ya | Tidak | Tidak |
| `sidik:read` | * | Ya | Ya | Ya |
| `sidik:review` | * | Tidak | Ya | Tidak |
| `bukti:read` | * | Ya | Ya | Ya |
| `bukti:write` | * | Ya | Ya | Tidak |
| `lapor:read` | * | Ya | Ya | Ya |
| `lapor:manage` | * | Tidak | Tidak | Ya |
| `rekam:read` | * | Ya | Ya | Ya |
| `settings:read` | * | Ya | Ya | Tidak |
| `settings:write` | * | Tidak | Tidak | Tidak |
| `tilik:read` | * | Ya | Ya | Ya |
| `tilik:manage` | * | Tidak | Tidak | Ya |
| `tilik:official` | * | Tidak | Tidak | Ya |
| `rintis:read` | * | Ya | Tidak | Ya |
| `rintis:write` | * | Ya | Tidak | Tidak |
| `lacak:read` | * | Ya | Ya | Ya |
| `lacak:write` | * | Ya | Tidak | Tidak |
| `mata:read` | * | Ya | Ya | Ya |
| `mata:write` | * | Ya | Tidak | Tidak |
| `pantau:read` | * | Ya | Ya | Ya |
| `pantau:manage` | * | Tidak | Tidak | Ya |
| `operasi:read` | * | Ya | Ya | Ya |
| `operasi:manage` | * | Ya | Tidak | Tidak |

## Pemetaan endpoint

Sumber [api.py](../sibertrace/api.py), [deps.py](../sibertrace/deps.py), [security.py](../sibertrace/security.py).

| Operasi | Permission / kontrol |
|---|---|
| `/api/kendali/summary` | `kendali:read` |
| Baca sources/candidates/detail/jobs | `jelajah:read` |
| Tambah/enable source, impor, tambah kandidat | `jelajah:write` |
| Pipeline kandidat/batch, cancel, `/api/pipeline/process` | `pipeline:run` |
| `/api/sidik/queue` | `sidik:read` |
| Sidik claim/release/transisi | `sidik:review` ditambah claim/status/fencing |
| Baca daftar/detail bukti | `bukti:read` |
| Verifikasi bukti | `bukti:write` |
| Baca daftar/detail/ekspor laporan | `lapor:read`; ekspor juga memeriksa integritas/profil/lifecycle |
| Buat/claim/release/status laporan atau item | `lapor:manage`; pengiriman perlu claim hidup milik pengguna |
| Audit/security events | `rekam:read` |
| Baca settings/provider | `settings:read` |
| Ubah settings/mode/izin/verifikasi kompetisi/enable provider | `settings:write`, saat ini admin saja |
| Tilik: ringkasan, daftar, detail, riwayat, availability resmi | `tilik:read` |
| Tilik: rintis, periksa, antrean, klaim, lepas, kirim, ambil cadangan | `tilik:manage` |
| Tilik: impor hasil resmi atau panggil API resmi | `tilik:official` + gate `izin.tilik_api`/API aktif |
| Rintis: baca ringkasan/domain/run/riwayat | `rintis:read` |
| Rintis: run/jeda, izin sumber | run/jeda `rintis:write`; izin sumber `settings:write` |
| Lacak: baca relasi/graph | `lacak:read` |
| Lacak: analisis/review relasi | `lacak:write` |
| Mata: baca/analisis visual | `mata:read` / `mata:write` |
| Pantau: baca kasus/pantauan/notifikasi | `pantau:read` |
| Pantau: kelola kasus/pantauan/jalankan | `pantau:manage` |
| Operasi: baca daftar/detail | `operasi:read` |
| Operasi: buat/siklus/status | `operasi:manage` |

Ekspor GET memakai `lapor:read`, **bukan** khusus operator. Reviewer tidak otomatis boleh mengelola laporan; operator tidak otomatis boleh menjalankan pipeline/mengubah jaringan. Login/logout/me memiliki logika sesi sendiri; `/healthz` dan `/api/health` publik. Static frontend bukan batas otorisasi API.

## Sesi dan CSRF

- Cookie `sibertrace_session` atau header persis `Authorization: Bearer ...` membawa token sesi. Bearer mengambil prioritas atas cookie; validasi tetap melalui DB.
- Sesi invalid/kedaluwarsa menghasilkan 401; permission tidak diberikan menghasilkan 403. Cookie login HttpOnly/SameSite=Lax dan Secure saat request HTTPS. Regresi HTTPS gagal sebelum fix, lalu suite lulus. HTTP lokal tetap didukung untuk simulasi; deployment harus memaksa HTTPS dan mempercayai forwarded scheme hanya dari proxy tepercaya. Konfigurasi proxy belum diuji.
- `SIBERTRACE_CSRF_ENFORCE` default `true`. [CSRFGuard](../sibertrace/app.py) memeriksa `POST`, `PUT`, `PATCH`, `DELETE`.
- Header berawalan persis `Bearer ` melewati CSRF, bukan auth/permission endpoint.
- Tanpa Bearer, adanya cookie sesi atau Origin memicu same-origin. Origin didahulukan atas Referer. Saat pemeriksaan berjalan, origin hilang/invalid atau beda skema/host/port menghasilkan 403; port default dinormalisasi.
- Tanpa cookie sesi dan tanpa Origin, middleware tidak mewajibkan Referer. GET tidak diperiksa CSRF; kontrol lifecycle ekspor tetap penting.
- Scheme/Host berasal dari request deployment; pengaturan proxy tepercaya tidak terbukti hanya oleh tes fungsi origin.

## Gate jaringan terpisah dari role

Sumber [mode_lock.py](../sibertrace/mode_lock.py), [config.py](../sibertrace/config.py). Izin aplikasi bukan pengganti otorisasi hukum pemilik target.

| Kontrol | Nilai/perilaku |
|---|---|
| `SIBERTRACE_PROFILE` | Default `simulasi`; DB/bukti per profil. Simulasi hanya mode simulasi; investigasi/kompetisi boleh simulasi atau mode nyata yang cocok. |
| Setting DB `mode` | Tidak dikenal/tidak memenuhi syarat menjadi simulasi melalui `effective_mode`. |
| `izin.sumber`, `izin.jaringan` | JSON object; `allowed` boolean `true`, timestamp `allowed_at` atau `verified_at` terbaca dan bukan masa depan, `allowed_by` tidak kosong, `expires_at` belum lewat, dan `scope` memuat mode target (`investigasi`/`kompetisi`) atau `semua`. |
| `verifikasi.aturan_kompetisi` | Kompetisi perlu `verified: true`, timestamp bukan masa depan, `verified_by`, `sumber` tidak kosong. |
| `jadwal.kompetisi` | `start_submit < end_submit`; jadwal bukan izin atau pembatas waktu operasi saat ini. |
| `network_kill_switch` | Setting DB harus literal string `false` untuk membuka gate ini; hilang, rusak atau `true` memblokir. Seed mengunci `true`. |
| `SIBERTRACE_AI_DEFAULT_PROVIDER` | Default `none`; pilihan provider tidak memberi izin jaringan. Guard simulasi mendahului konstruksi provider jaringan. |

Pencabutan izin mengembalikan mode efektif ke simulasi. Timestamp tanpa zona dianggap UTC. Izin dengan timestamp masa depan, tanpa `expires_at`, sudah kedaluwarsa, atau scope tidak cocok ditolak fail-closed. Tampilan summary kill switch invalid sama-sama fail-closed. Deployment proxy/HTTPS final masih perlu validasi operasional.

## Bukti dan batas

[Tes security](../sibertrace/tests/test_security_controls.py), [mode](../sibertrace/tests/test_mode_lock.py), [review fencing](../sibertrace/tests/test_review_fencing.py), [laporan](../sibertrace/tests/test_report_controls.py), [pipeline](../sibertrace/tests/test_pipeline.py) memberi cakupan terbatas. Suite gabungan **923 passed in 67.90s** pada 2026-11-29. [Matriks otorisasi](../sibertrace/tests/test_authorization_matrix.py): 98 route API terlindungi (termasuk Rintis/Lacak/Pantau/Mata/Operasi/Tilik), 240 kombinasi role-ditolak, penolakan anonim/sesi expired/role tanpa izin, dan assertion least-privilege untuk grant sensitif. Review independen snapshot `86cb036` selesai; temuan Medium diperbaiki dan diverifikasi ulang pada `0d4175f` (F1–F6 `VERIFIED`). Browser E2E impor duplikat + buka kandidat terinvestigasi → review → ekspor PASS di namespace jaringan offline; proxy deployment belum diuji. Target nyata/AI eksternal sengaja tidak diuji.

Sesi, backup dan permission DB sensitif. Ikuti [BACKUP-RESTORE](BACKUP-RESTORE.md); jangan masukkan kredensial/DB/token/bukti privat ke arsip publik.
