# SiberTrace

**Telusuri Jejak, Lindungi Negeri.** Mesin investigasi siber untuk
pemberantasan website ilegal di Indonesia (kompetisi IMPHNEN).

Bidang: membantu tim menemukan, memprioritaskan, memvalidasi, dan melaporkan
website ilegal **unik, valid, ber-bukti kuat** dalam 24 jam kompetisi.

## Identitas

- 13 modul berbahasa Indonesia: Kendali, Jelajah, Saring, Sisir, Jejak, Nalar,
  Mata, Jaring, Sidik, Bukti, Lapor, Tameng, Rekam.
- Lapisan operasional terpisah: Rintis (penemuan domain), Lacak/Jaring
  (korelasi), Pantau (watchlist), Operasi (satu siklus), Tilik (dedup,
  prioritas, antrean, pengiriman manual). Bukan modul utama ke-14 dan bukan
  bank kandidat kedua; lihat [STATUS-FITUR](docs/STATUS-FITUR.md).
- Bahasa UI: Indonesia. ID: `sibertrace`.

## Stack

- Backend: FastAPI + SQLAlchemy 2 + SQLite (Alembic), Pydantic v2.
- Frontend: static SPA (vanilla JS), served oleh FastAPI.
- AI: adapter OpenAI-compatible (termasuk 9Router) dan DeepSeek dengan pusat
  penyedia, routing per tugas, fallback, health, Playground, budget global + provider,
  dan estimasi biaya;
  deterministik dahulu, AI opsional. Kunci API terenkripsi terpisah dari DB.
- Mode default: `simulasi` (zero jaringan; fixture lokal).

## Instalasi

```bash
python -m pip install -e '.[dev]'
python -m uvicorn sibertrace.app:app --reload
```

Seeder membuat akun awal, sumber, provider, pengaturan, dan dataset simulasi
(mode `simulasi`). Kredensial awal: `sibertrace_data/credentials_simulasi.txt`
(mode 0600) — rotasi setelah produksi.

## Perintah utama

```bash
python -m pytest -q          # unit + API + pipeline; angka aktual di HASIL-PENGUJIAN.md
python -m sibertrace.bench   # benchmark dataset sintetis
python -m sibertrace.bench --keep  # simpan hasil ke sibertrace_data/bench/
python -m sibertrace.bench_scale   # impor/API 100-100k kandidat
python -m sibertrace.bench_korelasi  # dedupe + korelasi 100-100k terpisah
python sibertrace/tests/run_browser_smoke.py  # smoke Chromium headless
python -m sibertrace.tilik_sim --n 120 --seed 7  # simulator Tilik offline
```

## Sumber data & mode

Python >=3.11. Distribusi source dan wheel memuat `frontend/`; wheel build/install
terisolasi sudah diverifikasi lokal. Status acceptance dan batas tersisa tercatat
di `docs/STATUS-FITUR.md` dan `docs/REMEDIATION.md`.

- `simulasi`: pipeline hanya membaca fixture lokal (`sibertrace/data/fixtures/sites.json`).
- `investigasi`: Sisir memakai fetch guard SSRF (whitelist IP publik, redirect
  revalidasi, batas ukuran). Pengguna mengaktifkan melalui `/api/settings`.
- `kompetisi`: terkunci sampai jadwal resmi diverifikasi; tidak ada akses
  jaringan dan tidak ada submit otomatis.

## Sumber data eksternal

Hanya aktif setelah ketentuan diverifikasi (cari → impor → verifikasi).
Dataset sintetis berlabel `simulasi=true`; tidak ada bukti nyata palsu.

## Modul 13 — status implementasi

| Modul | Implementasi | Tes |
|---|---|---|
| Kendali | ringkasan DB + antrean + aktivitas | test_api |
| Jelajah | impor + manual + file + fixture + kuota | test_pipeline |
| Saring | dedupe kunci kompetisi + pencegahan berulang | test_urls |
| Sisir | fixture/fetch guard + ekstrak HTML | test_pipeline |
| Jejak | fakta domain fixture (registrasi/TLS) | test_pipeline |
| Nalar | klasifikasi hibrida (aturan+teks+konteks+bukti+AI) | test_benchmark |
| Mata | analisis struktur HTML, gambar/alt, palet, SimHash visual; OCR terkunci | test_mata_operasi |
| Jaring | graph relasi Lacak, SVG aman di UI | test_rintis_lacak_pantau |
| Sidik | state machine + klaim antrean + review | test_sidik |
| Bukti | snapshot SHA-256 + verifikasi | test_pipeline |
| Lapor | draf + ekspor TXT/CSV/JSON + status eksplisit | test_api |
| Tameng | sesi, RBAC, rate limit, header, kill switch | test_api |
| Rekam | audit append-only (trigger DB) | test_api |

## Keamanan

- Sesi: cookie HttpOnly+SameSite=Lax, token acak 32B, TTL memakai `session_ttl_s`.
- Lockout: password salah ter-throttle lintas sumber; password benar dapat memulihkan
  akun saat lockout aktif dan menghapus state lockout akun.
- Password: PBKDF2-HMAC-SHA256 (210k iterasi).
- SSRF: blok loopback/private/link-local/reserved/CGNAT; revalidasi
  redirect; batas 512 KB; timeout 10s.
- Rate limit: fixed window 120/menit per IP.
- Audit: trigger SQLite menolak UPDATE/DELETE pada `audit_logs`.
- Secrets: tidak ada kredensial di kode; `.env` di `.gitignore`; API key provider AI dienkripsi Fernet (`data_dir/secret.key` mode 0600 atau `SIBERTRACE_SECRET_KEY`) dan tidak ikut backup DB.
- Egress AI terpisah dari crawler: HTTPS wajib untuk remote, HTTP hanya loopback yang disetujui, redirect/metadata/privat diblok.

## Status verifikasi

Semua angka di `HASIL-PENGUJIAN.md` berasal dari eksekusi nyata. Snapshot
2026-11-29: suite tree kerja **998 passed** (Python 3.14 lokal), browser
E2E impor kandidat baru → pipeline → review → draf → ekspor PASS di namespace offline,
smoke 12 rute, wheel build/install terisolasi, dan migrasi fresh ke
`0010_rintis_run_heartbeat` lulus. CI tree kerja belum tersedia; CI historis
`825ea93` bukan bukti perubahan lokal ini. Review independen RV-006 selesai;
F1–F6 `VERIFIED` pada `0d4175f`.
Tilik hanya memberi indikasi internal; status duplikat/verifikasi resmi tetap
`BELUM DIKETAHUI` sampai hasil panitia diimpor melalui jalur sah. Tidak ada
submit otomatis atau akses akun peserta lain. Sumber publik Rintis, crawling
nyata, OCR, Netra, Ollama, dan provider AI nyata (9Router/DeepSeek) tetap
terkunci/belum diuji. Lihat [STATUS-FITUR](docs/STATUS-FITUR.md),
[AI-9ROUTER](docs/AI-9ROUTER.md), dan [PERFORMA](docs/PERFORMA.md).
