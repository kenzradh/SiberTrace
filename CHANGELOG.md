# Changelog — SiberTrace

## 0.1.0 — 2026-11-28

### Fondasi
- Backend FastAPI + SQLAlchemy 2 + SQLite (Alembic, migrasi `9102b9a97943_skema_awal_sibertrace`).
- Mode simulasi default (zero jaringan; fixture lokal).
- Tameng: sesi HttpOnly+Lax, PBKDF2-HMAC-SHA256, rate limit 120/menit, header keamanan, SSRF guard, kill switch jaringan.
- Rekam: audit append-only (trigger SQLite), security events.

### Pipeline investigasi
- jobs + checkpoint atomik; retry terbatas (backoff 2^n); pembatalan antar-tahap; pemulihan yatim; idempotensi per tahap.
- Sisir: fixture/fetch guard → ekstrak judul/meta/teks/link.
- Nalar: klasifikasi hibrida (aturan+teks+konteks+bukti+AI, skor 0-100 dengan penjelasan).
- Bukti: SHA-256 dari konten + snapshot HTML.
- Saring: dedupe kunci kompetisi (rule tertulis) + kemiripan judul.

### Sidik & Lapor
- State machine review manusia (klaim antrean 15 mnt).
- Lapor: draf dari kandidat `disetujui_dilaporkan`, ekspor TXT/CSV/JSON, status internal vs resmi.

### Kendali & observasi
- Per-status/per-kategori/per-risiko, antrean, laporan, aktivitas terakhir, sumber daya.
- Benchmark `python -m sibertrace.bench` (precision/recall/F1/FPR/dedup/waktu/RAM).

### Frontend
- Static SPA (teks, JavaScript vanilla), served oleh FastAPI: Kendali, Jelajah, Sidik, Bukti, Lapor, Rekam.

### Pengujian
- 26 tes (unit+integrasi+API) hijau. Benchmark deterministik divalidasi.

### Masih terbuka
- Mata (OCR), Jaring (relasi domain): belum diimplementasi; diroadmap.
- Ollama/DeepSeek/Netra: provider dikonfigurasi, belum diverifikasi endpoint nyata.
- Next.js frontend: vanilla SPA ditempuh sementara; evaluasi setelah kompetisi.
- Tidak ada submit otomatis; tidak ada crawling tanpa izin; tidak ada keputusan hukum oleh AI.
