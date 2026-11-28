# Arsitektur Investigasi SiberTrace

## Prinsip

Mesin investigasi berupa **pipeline tahap-berbatas (bounded stages)** di atas satu
basis data. Setiap tahap independen, idempoten, dan dapat dijalankan ulang tanpa
duplikasi data. UI adalah pengawas, bukan pendorong — seluruh alur bisa dijalankan
via API/CLI tanpa antarmuka.

## Model eksekusi

- **jobs**: tabel antrean. Baris per `(candidate_id, stage, pipeline_version)`.
  Status: `antrian, berjalan, selesai, gagal, dibatalkan, diatur_ulang`.
- **Worker in-process**: task asyncio di FastAPI, polling 1 dtk, concurrency `pipeline.concurrency` (default 3). Cukup untuk laptop kelas konsumen; upgrade path: worker eksternal (mis. multiprocessing) bila antrean >1000 kandidat.
- **Checkpoint**: hasil tiap tahap disimpan sebagai JSON di `scan_results` + baris `jobs` diperbarui **dalam satu transaksi** (checkpoint atomik). Rerun tahap: upsert berdasarkan kunci unik.
- **Retry**: `attempts < max_attempts` (default 3). Backoff eksponensial sederhana (2^n dtk) di `next_retry_at`. Non-blok (Jejak, Mata) tidak menahan kandidat bila gagal: tahap berikutnya berjalan dengan penanda `tidak_tersedia`.
- **Pembatalan**: `cancel_requested=1`; worker mengecek antar-tahap dan di tengah fetch (callback timeout). Kandidat tidak hilang; bisa dijalankan ulang.
- **Pemulihan saat startup**: job `berjalan` yatim → `diatur_ulang` + `cancel_requested`, lalu dijalankan ulang dari checkpoint terakhir.
- **Isolasi fetch**: httpx client per job, timeout 10 dtk, max 512 KB, tanpa cookies aplikasi, `User-Agent: SiberTrace/1.0 (+investigasi-sim)`, redirect ≤3 dengan revalidasi SSRF per lokasi.

## Alur per kandidat

```
impor (Jelajah) → validasi URL + dedupe key (Saring awal)
  → job sisir      : fetch fixture/nyata → ekstrak judul, meta, teks, link
  → job jejak      : fakta domain (fixture/real) → domain_facts
  → job nalar      : skor hibrida → risk_scores + ai_analyses (jika AI)
  → job bukti      : snapshot teks + SHA-256 → evidence
  → job saring2    : cek duplikat lintas kandidat (content-similarity ringan: hash judul)
  → sidik          : antrean manusia (bukan job; status di candidates)
  → lapor          : draf hanya dari kandidat `disetujui_dilaporkan`
```

Setiap baris menyimpan: `mulai, selesai, hasil (JSON), error, attempts`.

## Kegagalan & idempotensi

- Fetch timeout/404: `scan_results` menyimpan status; kandidat tetap valid untuk review (404 bisa relevan: situs mati pasca-pemblokiran).
- Error parsial (HTML tak bisa diparse): lanjut dengan data parsial + `quality` turun.
- Rerun pipeline kandidat yang sudah `selesai`: versi pipeline baru (`pipeline_version`) bila aturan/skor berubah; versi lama dipertahankan untuk audit.
- Kandidat `sudah_dilaporkan` tidak diimpor ulang (cek dedupe key + laporan terbuka).

## Batas ukuran

| Item | Default | Konfigurasi |
|---|---|---|
| Respons fetch | 512 KB | `sisir.max_response_bytes` |
| Teks terekstrak | 200 KB | `sisir.max_text_chars` |
| Timeout koneksi | 10 dtk | `sisir.timeout_s` |
| Concurrency | 3 | `pipeline.concurrency` |
| Retry per tahap | 3 | `pipeline.max_attempts` |
| Redirect | 3 | `sisir.max_redirects` |
