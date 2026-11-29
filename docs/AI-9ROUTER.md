# 9Router dan Pusat Penyedia AI

9Router tidak punya adapter khusus. Aplikasi memakai satu adapter
OpenAI-compatible: `POST {base}/chat/completions` dan `GET {base}/models`.
Dengan begitu 9Router, DeepSeek, gateway internal, dan server kompatibel lain
memakai jalur yang sama. Base URL diisi operator; aplikasi tidak menebak host.

Dokumen ini operasional. Status pengujian dan batas ada di
[STATUS-FITUR](STATUS-FITUR.md) dan [HASIL-PENGUJIAN](../HASIL-PENGUJIAN.md).

## Konfigurasi provider

UI: **Pengaturan → AI**. API: `POST /api/nalar/providers` (izin
`settings:write`).

Contoh 9Router:

```json
{
  "nama": "9Router",
  "slug": "sembilan-router",
  "koneksi": "openai",
  "endpoint": "https://HOST-9ROUTER/v1",
  "auth_mode": "bearer",
  "api_key": "ISI-DI-UI",
  "model": "kenari/qwen3-8-27b-uncensored",
  "enabled": false,
  "timeout_s": 60,
  "max_concurrency": 2,
  "max_input_tokens": 4000,
  "max_output_tokens": 256,
  "budget_daily_tokens": 200000,
  "budget_monthly_tokens": 0
}
```

Aturan yang ditegakkan:

- `endpoint` remote wajib HTTPS, tanpa query/fragmen/userinfo, dan tidak boleh
  berakhiran `/models`. HTTP hanya untuk loopback dengan `koneksi: "lokal"`.
- `api_key` disimpan terenkripsi di kolom `api_key_enc`; GET tidak pernah
  mengembalikan nilai asli, hanya fingerprint pendek.
- `auth_mode` `bearer` memakai key tersimpan atau env `api_key_env`.
  `auth_mode: "env"` tidak menyimpan key di DB. `auth_mode: "none"` hanya untuk
  provider lokal/offline.
- Provider baru default `enabled: false` kecuali payload mengirim `enabled: true`.
  Aktifkan hanya setelah uji koneksi dan izin/biaya jelas.
- `koneksi: "openai"` dipakai untuk 9Router. `lokal` hanya loopback. `offline`
  tidak boleh punya endpoint.

## Kunci rahasia

Kunci Fernet hidup di `data_dir/secret.key` (dibuat otomatis, mode `0600`) atau
di env `SIBERTRACE_SECRET_KEY` (kunci Fernet valid). Tidak ada fallback
plaintext.

- Jangan commit `secret.key`, `.env`, atau database.
- `secret.key` **tidak** ikut backup DB. Setelah restore, key harus dipasang
  ulang lewat UI atau env; tanpa itu statusnya `kunci_tidak_terbaca`, bukan 500.
- Bila memakai env, pulihkan bersama konfigurasi deployment. Jangan menyalin
  file key ke mesin yang tidak berhak.
- Rotasi: ganti `secret.key`/env lalu pasang ulang API key setiap provider.
  Key lama tidak bisa didekripsi; ini disengaja.

## Gate jaringan

Dua gate berbeda:

| Gate | Dipakai | Syarat |
|---|---|---|
| Mode/izin jaringan | Pipeline Nalar, test provider, discovery | Profil bukan `simulasi`, izin jaringan aktif, kill switch terbuka |
| `ai.egress_test` | Uji koneksi dan discovery katalog | `true` lewat `POST /api/nalar/egress-test` |

Saat `simulasi` atau gate tertutup, discovery memakai katalog mock deterministik
dan tidak mengirim paket. Test koneksi mengembalikan `mode: "mock"`. Pipeline
tidak pernah membangun provider jaringan pada mode simulasi.

Pemisahan ini penting: mengaktifkan `ai.egress_test` tidak membuka crawl,
tidak membuka mode kompetisi, dan tidak mengirim laporan. Crawler tetap memakai
SSRF guard sendiri; provider AI memakai guard egress sendiri (DNS publik,
tanpa redirect, batas ukuran katalog 1 MiB).

## Routing per tugas

`GET /api/nalar/routes` dan `POST /api/nalar/routes` mengelola empat tugas:

- `klasifikasi` — dipakai pipeline Nalar saat ini.
- `ringkasan`, `vision`, `embedding` — rute disimpan untuk pemakaian berikutnya;
  belum ada pemanggil pipeline.

Payload:

```json
{
  "task": "klasifikasi",
  "provider_slug": "sembilan-router",
  "model_id": "kenari/qwen3-8-27b-uncensored",
  "fallback_provider_slug": "echo",
  "fallback_model_id": "echo-rules"
}
```

Yang disimpan hanya slug dan model di `SystemSetting` kunci `ai.routes`. API key
tetap di provider masing-masing. Validasi menolak provider/model yang tidak ada
atau ditandai tidak tersedia.

Urutan pipeline:

1. Rute `klasifikasi`; bila kosong, fallback ke `ai.provider`/`ai.model`.
2. Provider primary dicoba lebih dulu.
3. Hanya bila hasil bukan `sukses`, provider fallback dicoba.
4. Fallback dilewati bila slug sama, nonaktif, tidak tersedia, tanpa key, atau
   diblokir mode/izin.
5. Bila semua gagal, klasifikasi deterministik tetap berjalan dan `ai_analyses`
   mencatat status `error`/`diabaikan`.

## Kesehatan provider

`POST /api/nalar/providers/{id}/test` mengirim `GET /models` bila gate terbuka.
Respons menyimpan `last_test_status` dan `last_test_latency_ms`. Status yang
dipetakan: `ok`, `mock`, `tanpa_key`, `kunci_tidak_terbaca`, `unauthorized`
(401/403), `gagal`, dan `timeout`/galat jaringan lain. Pesan tidak memuat key
atau header otorisasi. `POST /api/nalar/providers/{id}/discover` mengimpor
katalog (maksimal 500 model per panggilan, idempoten).

Kesehatan bukan jaminan kualitas model. Uji koneksi tidak menguji klasifikasi.

## Budget dan biaya

- Anggaran efektif yang ditegakkan pipeline: `ai.daily_token_budget`
  (default 200.000 token/hari). Reservasi penuh dicatat durable sebelum
  panggilan; sisa anggaran tidak cukup berarti AI dilewati, bukan dipaksa.
- `budget_daily_tokens` harian per provider ditegakkan sebagai reservasi scope
  `provider:<slug>`; nilai `0` menonaktifkan batas provider tersendiri.
- Ledger reservasi memeriksa global dan provider dalam satu transaksi. Reservasi
  dibebankan sebelum panggilan dan tidak dikembalikan bila provider gagal.
  Angka adalah estimasi admission, bukan tagihan vendor. `budget_monthly_tokens`
  tetap konfigurasi saja.
- `GET /api/nalar/pemakaian?days=30` menghitung request, token, kegagalan,
  p50/p95, dan estimasi USD dari harga katalog model. Estimasi ini bukan tagihan
  vendor; `request_tanpa_harga` menunjukkan request yang tidak bisa diestimasi.
- Biaya nyata 9Router bergantung tarif akun operator. Aplikasi tidak mengklaim
  angka tagihan.

## Playground dan perbandingan

- `POST /api/nalar/playground` menerima `{title, text, provider_slug, model_id}`.
  Tanpa slug, dipakai `EchoProvider`. Mode simulasi selalu memakai Echo dan
  tidak pernah jaringan.
- `POST /api/nalar/bandingkan` menerima 1–5 target provider/model dan
  mengembalikan hasil tiap target. Target yang diblokir dikembalikan sebagai
  `status: "diblokir"` dengan alasan, bukan menggagalkan seluruh permintaan.
- Keduanya menandai hasil `sintetis: true`; ini alat uji, bukan bukti akurasi
  dunia nyata.
- Izin `settings:write` diperlukan. Playground tidak menulis `ai_analyses`
  pipeline dan tidak mengubah status kandidat.

## Backup dan restore

Backup DB tidak memuat `secret.key` dan tidak memuat kunci env. Prosedur:

1. Backup database + sidecar ledger AI seperti di
   [BACKUP-RESTORE](BACKUP-RESTORE.md).
2. Simpan `secret.key` atau nilai `SIBERTRACE_SECRET_KEY` di tempat rahasia
   terpisah, dengan kontrol akses setara database.
3. Restore DB ke path baru, verifikasi, lalu pulihkan key.
4. Buka UI AI, uji koneksi, dan pasang ulang key yang gagal didekripsi.
5. Jangan menyalin key dari mesin lama tanpa rotasi bila ada dugaan kebocoran.

## Batas yang masih terbuka

- Provider 9Router/DeepSeek nyata belum diuji tanpa kredensial dan izin.
- Routing `ringkasan`, `vision`, `embedding` belum dipanggil pipeline.
- Budget harian provider ditegakkan sebagai scope `provider:<slug>` bersama budget global
  dalam satu reservasi atomik. Batas bulanan masih konfigurasi saja.
- Estimasi biaya memakai harga katalog; harga yang tidak tersedia dihitung
  sebagai tidak diketahui.
- Tidak ada jaminan ketersediaan, kualitas, atau kepatuhan penyedia eksternal.
- Playground/bandingkan bukan evaluasi benchmark dan tidak boleh dipakai sebagai
  bukti akurasi kompetisi.
