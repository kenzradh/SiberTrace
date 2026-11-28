# SiberTrace — Rancangan Produk dan Mesin Investigasi (v2)

Tanggal: 2026-11-28 · Status: disetujui, implementasi dimulai.

## Tujuan

Mesin investigasi yang membantu tim menemukan, memprioritaskan, memvalidasi, dan
melaporkan website ilegal unik dengan bukti memadai pada kompetisi IMPHNEN,
sesuai aturan. **Tujuan utama: sebanyak mungkin entri unik, valid, tidak
duplikat.** Dashboard adalah alat sekunder; mesin investigasi adalah inti.

Prinsip: **investigasi dahulu, kualitas bukti dahulu, keamanan dahulu, tampilan kemudian.**

## Aturan kompetisi (diverifikasi dari imphnen.dev, diakses 2026-11-28)

- Satu entri = satu link/domain. HTTP(S), tanpa port, tanpa kredensial, bukan IP/localhost, ≤300 karakter.
- Dedup kunci: buang skema, `www.`, huruf besar di nama domain, query, fragmen, garis miring akhir. **Path tetap dihitung, peka huruf besar-kecil.** Subdomain berbeda = link berbeda.
- Klaim yang Menunggu/Valid memegang link; Ditolak tidak. Entri berikutnya = Duplikat (0 poin).
- Panitia menilai manual (Valid +1 / Ditolak 0). Panitia menyatakan tidak membuka link saat submit.
- Submit: 5 Des 00.00 → 6 Des 00.00 WIB (24 jam). Pengumuman 14 Des.
- **Belum terverifikasi:** endpoint/API submit, batch limit, izin crawling/AI vendor, definisi kategori. Tidak diasumsikan ada submit otomatis.

## Arsitektur

- Modular monolith FastAPI + SQLAlchemy 2 + SQLite (Alembic). Next.js (target akhir UI).
- Pipeline investigasi berbasis tabel `jobs` + checkpoint JSON per tahap; tanpa Redis; worker in-process.
- Mode: `simulasi` (default; zero jaringan), `investigasi`, `kompetisi` (terkunci sampai aturan diverifikasi).
- Dataset sintetis + fixture situs lokal sebagai pengganti jaringan; adapter sumber data (port) agar source nyata bisa ditambahkan tanpa mengubah inti.
- AI: adapter interface; deterministik dahulu; AI opsional, terstruktur, divalidasi skema; AI bukan keputusan hukum.
- Tim: role (admin/analyst/reviewer), klaim antrean review (`claimed_by`+timeout) mencegah kerja ganda; semua keputusan manusia tercatat.

## 13 Modul (target akhir; semua dipertahankan)

| Modul | Peran inti | Status |
|---|---|---|
| Kendali | statistik DB, health, queue, mode | fondasi |
| Jelajah | mesin penemuan & pengelolaan kandidat dari sumber publik berizin (adapter) | fondasi + adapter offline |
| Saring | normalisasi, dedup kunci kompetisi, filter, pencegahan laporan berulang | fondasi |
| Sisir | pemeriksaan konten publik aman/terisolasi, batas ukuran/waktu/concurrency | fondasi (fixture) + guard jaringan |
| Jejak | DNS/RDAP/TLS/registrasi domain dari data publik, fakta vs dugaan | adapter offline |
| Nalar | klasifikasi hibrida: aturan→teks→konteks→AI→bukti, skor 0–100 dijelaskan | fondasi |
| Mata | OCR gambar (Tesseract/local), penandaan area temuan | tahap 5 |
| Jaring | grafik relasi domain; tiap relasi: jenis, sumber, bukti, keyakinan | tahap 5 |
| Sidik | state machine review manusia, prioritas, riwayat | fondasi |
| Bukti | snapshot + SHA-256, provenance, retensi, mask PII | fondasi |
| Lapor | draf, kelengkapan, ekspor TXT/CSV/JSON, status internal vs resmi terpisah | fondasi |
| Tameng | RBAC, sesi, SSRF guard, rate limit, kill switch jaringan, security headers | fondasi |
| Rekam | audit log append-only (trigger DB), tanpa rahasia, ekspor | fondasi |

## Mesin investigasi (inti)

Pipeline per kandidat (setiap tahap: status, waktu mulai/selesai, hasil, error):

```
Jelajah(impor/penemuan) → Saring(awal) → Sisir(fetch/ekstrak) → Jejak(domain)
→ Nalar(hibrida) → Mata(jika gambar) → Bukti(snapshot+hash) → Saring(akhir)
→ Sidik(review manusia) → Lapor(draf/ekspor) → Rekam(pencatatan)
```

- **Checkpoint & idempotensi:** hasil tiap tahap disimpan ber-kunci `(candidate_id, versi_pipeline)`; rerun meng-upsert, tidak menduplikat.
- **Retry terbatas:** `max_attempts` per tahap (default 3); backoff sederhana; kegagalan dicatat, kandidat tetap lanjut ke tahap berikutnya bila tahap bersifat non-blok (mis. Jejak tidak tersedia → lanjut dengan label `tidak_tersedia`).
- **Pembatalan:** flag `job.cancel_requested`; worker cek antar-tahap; status `dibatalkan` persisten.
- **Pemulihan:** job `running` yatim saat startup → `gagal` atau `diatur ulang` sesuai checkpoint; tidak ada data setengah ditulis karena tiap tahap satu transaksi.
- **Isolasi:** fetch memakai client terpisah, tanpa cookie/kredensial aplikasi; batas respons 512 KB, timeout 10 dtk, concurrency 3 (konfigurasi).
- **Prioritas kandidat** (bobot konfigurasi, default): indikasi risiko (0.45), kualitas bukti (0.25), kemungkinan bukan-duplikat (0.20), kesegaran data (0.10). Output: antrean tertata, bukan keputusan otomatis.

## Nalar — klasifikasi hibrida

Skor 0–100 (skor indikasi risiko), terurai & dapat dievaluasi:

| Komponen | Bobot default | Sumber |
|---|---|---|
| Aturan deterministik | 0.40 | daftar frasa berbobot (judol, pinjol, scam, phishing) |
| Analisis teks | 0.25 | sinyal transaksional (deposit, withdraw, daftar agen, bonus) vs sinyal redaksional |
| Konteks | 0.20 | TLD, `.go.id`, byline/penulis, tanggal publikasi, kampanye, edukasi, disclaimer |
| Kualitas bukti | 0.15 | kelengkapan snapshot, judul, metadata, konsistensi |
| AI | ±10 | hanya jika adapter aktif, keyakinannya ≥0.7, keluaran lolos validasi skema |

Kategori: `judol`, `pinjol_ilegal`, `penipuan`, `phishing`, `netral`, `konteks_non_komersial` (berita/edukasi/kampanye/pemerintah).
Kategori bukan klaim hukum; setiap hasil memuat alasan + referensi bukti (bagian teks yang dipicu).

## Strategi sumber data (ringkas — detail: STRATEGI-SUMBER-DATA.md)

Adapter = port `SourceAdapter`: `discover() -> [CandidateSeed]`, `license`, `rate_limits`.
Fondasi: `ManualSource`, `FileSource` (CSV/TXT/JSON), `FixtureSource` (synthetic).
Sumber nyata (web archive, direktori, publikasi Komdigi/BI, dsb.) hanya aktif setelah ketentuan dipakai diverifikasi.

## Tameng (ringkas — detail: docs lama + implementasi)

- SSRF: blokir loopback/private/link-local/reserved/metadata; validasi ulang DNS per redirect; hanya IPv4/IPv6 publik.
- Input: pydantic + policy URL kompetisi; file: tipe & ukuran dibatasi; tidak ada eksekusi konten eksternal.
- Sesi: token acak 32B, expiry 12 jam, `HttpOnly`+`SameSite=Lax`; password PBKDF2-HMAC-SHA256 (stdlib).
- Rate limit: fixed window per IP (default 120/menit).
- Kill switch: `network_kill_switch` di system_settings; Sisir menolak jaringan saat aktif.
- Header: CSP default, X-Content-Type-Options, Referrer-Policy, HSTS.
- Audit: trigger SQLite `BEFORE UPDATE/DELETE` menolak perubahan `audit_logs` (append-only).

## Data (ERD inti)

```
users, sources, domains, candidates, investigations, jobs, scan_results,
domain_facts, ai_analyses, risk_scores, reviews, evidence, reports, report_items,
ai_providers, system_settings, audit_logs
```
Kunci unik: `candidates.dedupe_key`; `jobs(candidate_id, stage, pipeline_version)` unik; FK + CHECK constraint; transaksi pada transisi status & penyimpanan bukti. Detail: DATABASE.md (fase implementasi).

## Benchmark & pengujian

Dataset sintetis ≥24 situs: judol, pinjol, scam, phishing, berita, edukasi, kampanye anti-judi, pemerintah, kata kunci ambigu, duplikat, tidak aktif, prompt injection, URL janggal.
Diukur (dijalankan nyata, dicatat hasilnya): precision/recall/F1, FPR/FNR, laju dedup, waktu, RAM (resource.getrusage), konsistensi rerun.
Tes wajib: validasi URL & dedupe (sesuai aturan tertulis), state machine Sidik, pipeline idempotency & retry, integritas hash Bukti, statistik Kendali dari DB, ekspor Lapor.

## Cakupan: wajib / penting / jangka panjang

**Wajib kompetisi** (langsung memengaruhi poin): impor & penemuan kandidat, dedup kunci kompetisi, Sisir aman, Nalar hibrida, prioritas, Sidik manusia, Bukti hash, Lapor ekspor, audit.
**Penting**: Mata (OCR), Jejak (fakta domain), Jaring, multi-pengguna tim + klaim antrean, mode kompetisi, benchmark otomatis.
**Jangka panjang**: PostgreSQL, Redis/worker eksternal, GPU AI lokal, integrasi submit otomatis (hanya jika panitia mengizinkan), visualisasi lanjutan.

## Larangan (tetap berlaku)

Tidak ada submit otomatis, crawling tanpa izin, bypass CAPTCHA/auth, brute force,
bukti palsu, statistik palsu, atau skor tinggi hanya karena satu kata kunci.
