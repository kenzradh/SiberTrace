# Changelog — SiberTrace

## 0.2.0 — belum dirilis (2026-11-28)

### Fitur baru
- Pusat penyedia AI: adapter OpenAI-compatible/DeepSeek, CRUD provider lewat UI, discovery katalog, impor model idempoten, model aktif tanpa restart, kunci API terenkripsi Fernet (`secret.key` terpisah dari DB; env `SIBERTRACE_SECRET_KEY`), gate egress terpisah dari SSRF crawler, dan fallback aman saat kunci tidak terbaca.
- Tilik: lapisan lintas modul untuk deduplikasi internal/global, prioritas, antrean, klaim operator, pengiriman manual, dan verifikasi resmi. Status investigasi, pengiriman, duplikasi, review dan resmi dipisah; tidak ada submit otomatis. Lihat [docs/TILIK.md](docs/TILIK.md).
- CI GitHub Actions (suite 3.11/3.13, wheel, browser smoke) terverifikasi hijau 2026-11-28, release workflow, benchmark skala `bench_scale.py`, dan runner browser yang dapat dikonfigurasi env.

### Hardening dan regresi
- Profil/mode/izin fail-closed; kill switch membuka gate hanya pada literal `false`; pencabutan izin diuji.
- Batas byte/dekompresi/rasio, deadline kooperatif dan breaker SQLite bersama lintas worker; bukan strict timeout atau breaker lintas host.
- Hash teks tersimpan/path snapshot diperbaiki; lifecycle approval/ekspor/status laporan diperketat.
- Worker/reviewer fencing, cancel/recovery; heartbeat file mtime mencegah job hidup direbut, job basi requeue, claim multiproses diuji.
- Savepoint impor per URL dan parser/input validation; konflik injected bukan bukti writer simultan.
- Simulasi memblokir konstruksi provider AI jaringan; skor AI mensyaratkan kutipan utuh cocok dan confidence valid; reservasi budget penuh durable per profil dan double-charge usage baru diperbaiki.
- CSRF membandingkan skema/host/port; cookie Secure saat HTTPS; matriks role mengikuti permission literal.
- Backup/restore menolak overwrite/DB kosong, dan ledger budget AI dipulihkan sebagai sidecar; [prosedur](docs/BACKUP-RESTORE.md) tetap berlaku.
- Aset runtime wheel (frontend, alembic, fixture) disertakan; versi package/runtime 0.2.0.

### Status validasi
- Koordinator: **659 passed in 36.18s** (run akhir 2026-11-28). Hasil tes paralel tidak dijumlahkan.
- [Audit](AUDIT-IMPLEMENTASI.md), [hasil](HASIL-PENGUJIAN.md), [temuan](docs/SECURITY-FINDINGS.md), [remediasi](docs/REMEDIATION.md), [otorisasi](docs/AUTHORIZATION.md) membedakan regresi, hipotesis dan residual.
- Review independen batch selesai dan tiga temuan integrasi diperbaiki RED/GREEN. Browser smoke delapan halaman, wheel smoke dan benchmark klasifikasi/skala tersedia.
- Residual: strict timeout blocking, breaker lintas host/NFS, heartbeat lintas host, E2E UI review/ekspor penuh, dependency lock + fresh resolver + Python minimum, continuity billing provider nyata, persetujuan rilis akhir. Belum competition-ready.
- Mata/Jaring tetap rencana. Benchmark sintetis telah dituning, bukan pristine holdout. Target nyata dan AI eksternal sengaja tidak diuji.

## 0.1.0 — 2026-11-28

Catatan historis fondasi; bukan acceptance v0.2. Klaim di bawah dibatasi implementasi awal/fixture lokal.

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
- Suite fondasi pernah hijau; hitungan awal bukan jumlah final v0.2. Benchmark deterministik memakai fixture sintetis.

### Masih terbuka
- Mata (OCR), Jaring (relasi domain): belum diimplementasi; diroadmap.
- Ollama/DeepSeek/Netra: provider dikonfigurasi, belum diverifikasi endpoint nyata.
- Next.js frontend: vanilla SPA ditempuh sementara; evaluasi setelah kompetisi.
- Tidak ada submit otomatis; tidak ada crawling tanpa izin; tidak ada keputusan hukum oleh AI.
