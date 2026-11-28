# Status Fitur — SiberTrace v0.2

Pembaruan **2026-11-29**. Dokumen ini membedakan **dirancang**, **sebagian**,
**teruji offline**, **terverifikasi lokal**, dan **terkunci**. Status tidak
dinaikkan hanya karena kode atau tes ada.

| Label | Arti |
|---|---|
| Dirancang | Spesifikasi ada; belum ada implementasi yang bisa dijalankan. |
| Sebagian | Implementasi berjalan, tetapi acceptance belum lengkap. |
| Teruji offline | Unit/API/pipeline diuji pada profil `simulasi` tanpa jaringan. |
| Terverifikasi lokal | Diuji end-to-end di mesin lokal: migrasi fresh, browser, wheel. |
| Terkunci | Sengaja diblokir sampai izin, ketentuan, atau kredensial diverifikasi. |
| Belum diuji | Kode tersedia, tetapi integrasi eksternal nyata belum dijalankan. |

## Acceptance P1–P9

| ID | Acceptance | Status | Bukti / residual |
|---|---|---|---|
| P1 | Rintis menemukan domain baru dari sumber sah, provenance, checkpoint, izin | Teruji offline; sumber publik terkunci | [RINTIS](RINTIS.md), `test_rintis_lacak_pantau.py`, `test_mata_operasi.py`. Fixture sintetis; `public_mirror` menolak tanpa izin/lisensi. Item gagal menandai run `gagal` + cursor; resume CAS. Integrasi sumber nyata belum. |
| P2 | Lacak mengorelasikan blokir resmi dengan domain baru; skor terpisah; Jaring | Teruji offline | [LACAK](LACAK.md), `test_rintis_lacak_pantau.py`, benchmark `bench_korelasi.py`. Verdict berubah mereset review + audit. Relasi bukan bukti hukum; data lintas instalasi tidak ada. |
| P3 | Pantau kasus/watchlist/riwayat/status blokir/jadwal/notifikasi/pause/resume/arsip/audit | Teruji offline | [PANTAU](PANTAU.md), `test_rintis_lacak_pantau.py`. `run_due` mengklaim jadwal atomik sebelum periksa; pemeriksaan nyata tunduk izin; tidak ada scheduler latar mandiri selain pemicu eksplisit/Operasi. |
| P4 | Tilik dipertahankan, tidak dilebur ke satu modul besar | Sebagian | `tilik.py` + `tilik_official.py`; Rintis/Lacak/Pantau/Mata/Operasi punya modul sendiri. Pemecahan penuh `tilik.py` menjadi paket ditunda agar tidak merusak impor/API. |
| P5 | Optimasi `check_duplicates()`; benchmark dedupe dan korelasi terpisah 100–100k | Teruji lokal | [PERFORMA](PERFORMA.md), `bench_korelasi.py`. 100k: dedupe 0,300 s (sebelum 3,327 s); korelasi 6,695 s; 18.000 pasangan; RSS 776,9 MB. Bukan SLA. |
| P6 | Pusat provider AI: kustom, katalog, impor, routing, fallback, health, budget, Playground, banding, pemisahan konfigurasi, 9Router, `secret.key`, backup | Sebagian | [AI-9ROUTER](AI-9ROUTER.md), `test_ai_provider_center.py`, `test_pipeline.py`. Mock/offline teruji; provider nyata belum. Budget per provider belum ditegakkan terpisah. |
| P7 | Satu Operasi: Rintis + Lacak + Pantau + Impor→Saring→Sisir→Nalar+Mata+Jejak→Jaring+Bukti→Sidik→Tilik→Lapor, satu bank | Sebagian | [OPERASI](OPERASI.md), `test_mata_operasi.py`. Otomatis sampai Pantau; tahap `sidik_tilik_lapor` hanya melaporkan kesiapan. Sidik/persetujuan/kirim/laporan tetap manusia. |
| P8 | Dokumentasi sesuai implementasi dan batas | Terverifikasi lokal | README, TILIK, RINTIS, LACAK, PANTAU, OPERASI, AI-9ROUTER, STATUS-FITUR, AUDIT, HASIL, PROGRES, PERFORMA diperbarui pada 2026-11-29. `app.js` dipecah ke `pages-ops.js`. |
| P9 | Review independen dan hasil aktual dicatat | Belum selesai | Reviewer independen belum dijalankan pada snapshot final ini. Lihat bagian bawah. |

## Modul dan lapisan

| Fitur | Status | Catatan |
|---|---|---|
| Kendali | Teruji offline | Ringkasan SQL; kill switch rusak tampil aktif (fail-closed). |
| Jelajah | Teruji offline | Impor URL/manual/file/fixture; konflik impor diuji, writer simultan nyata belum. |
| Saring | Teruji offline | Dedupe kunci kompetisi; lihat Tilik untuk lapisan lanjutan. |
| Sisir | Teruji offline; jaringan nyata belum | Fixture + fetch guard SSRF, batas byte/dekompresi/deadline. |
| Jejak | Teruji offline | Fakta domain fixture; bukan intelijen domain nyata tervalidasi. |
| Nalar | Teruji offline; AI nyata belum | Klasifikasi hibrida; AI opsional dan dapat dimatikan. |
| Mata | Teruji offline | Analisis struktur HTML, gambar/alt, palet, SimHash visual. OCR piksel **terkunci**. |
| Jaring | Teruji offline | Graph dari relasi Lacak; edge hanya relasi yang lolos ambang. Frontend SVG, teks aman. |
| Sidik | Teruji offline | Review manusia, klaim, fencing; keputusan tidak otomatis. |
| Bukti | Teruji offline | Snapshot + SHA-256; hash bukan autentisitas sumber. |
| Lapor | Teruji offline | Draf/ekspor/status; pengiriman manual, tanpa submit otomatis. |
| Tameng | Teruji offline | Sesi, RBAC, rate limit, header, CSRF, kill switch. Deployment proxy belum. |
| Rekam | Teruji offline | Audit append-only lewat trigger; pemilik file DB tetap bisa mengubah file. |
| Tilik | Teruji offline | Dedup, prioritas, antrean, klaim, kirim manual, status resmi terpisah. Race multi-host belum. |
| Rintis | Teruji offline; publik terkunci | Fixture + adapter mirror lokal; tanpa izin ditolak. |
| Lacak | Teruji offline | Korelasi + skor relationship/risk/evidence terpisah. |
| Pantau | Teruji offline | Kasus, watchlist, status, notifikasi, audit; jaringan nyata terkunci. |
| Operasi | Teruji offline | Satu bank kandidat; siklus eksplisit; jeda/henti dicek antar tahap. |
| Pusat AI | Sebagian; provider nyata belum | Mock/offline, routing, fallback, health, Playground, estimasi biaya. |
| 9Router | Terkunci untuk verifikasi nyata | Adapter OpenAI-compatible siap; kredensial/izin/biaya belum diverifikasi. |
| Netra Runtime | Terkunci | Endpoint/skema belum dikonfirmasi; `available=false`. |
| Ollama | Belum diuji | Adapter lokal ada; tidak ada model/riwayat lokal yang diverifikasi. |
| OCR Tesseract | Terkunci | Tidak ada pemrosesan gambar otomatis. |
| Sumber publik Rintis | Terkunci | Butuh izin, verifikasi, dan lisensi yang dicatat admin. |
| Crawling/jaringan investigasi | Terkunci | Hanya aktif dengan profil/izin/kill switch; tidak diuji ke target nyata. |
| Submit laporan otomatis | Tidak ada | Pengiriman tetap manual; poin resmi tidak diprediksi. |

## Verifikasi snapshot ini

Angka berasal dari eksekusi nyata pada 2026-11-29, bukan penjumlahan laporan.

- Suite penuh gabungan: **916 passed, 0 failed, 62,89 s** (run langsung; Python 3.14 lokal).
- Browser smoke Chromium: login, **12 rute**, alur provider AI mock, kunci Tilik,
  payload HTML literal, dan E2E impor duplikat + buka kandidat terinvestigasi → review → ekspor **PASS**.
- Batas klaim: skor AI/kemiripan tidak mengubah status kandidat menjadi
  `terindikasi_ilegal`; KPI UI menyebutnya indikasi review, bukan putusan hukum.
- Wheel: `pip wheel . --no-deps` berhasil; wheel memuat frontend, alembic, dan
  modul baru.
- Migrasi fresh: `alembic upgrade head` ke `0006_tilik_official_ref_unique`,
  **37 tabel**, termasuk 11 tabel Rintis/Lacak/Pantau/Operasi.
- Benchmark korelasi 100/1.000/10.000/100.000: lihat [PERFORMA](PERFORMA.md).
- CI GitHub Actions: `1ebc536` hijau (run `46185604986`).

## Residual yang masih terbuka

1. Review independen P9 pada snapshot final.
2. Integrasi sumber publik Rintis dan crawling nyata; semuanya terkunci.
3. Provider AI nyata (9Router/DeepSeek/Ollama) dan billing nyata.
4. Budget per provider belum menjadi penegak terpisah.
5. Pemecahan penuh `tilik.py`.
6. Race multi-host/PostgreSQL, proxy/HTTPS deployment, heartbeat lintas host.
7. Upgrade dependency drift dan release workflow saat tag.
8. Recovery proses yang mati di tengah run Rintis berstatus `berjalan`.

Tes hijau tidak menutup fitur yang sengaja terkunci. Jangan membaca dokumen ini
sebagai izin untuk mengakses target nyata atau mengirim laporan.
