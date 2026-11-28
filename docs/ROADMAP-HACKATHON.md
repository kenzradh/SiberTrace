# Roadmap Hackathon (28 Nov → 6 Des 2026)

Konteks: pendaftaran tim ditutup **4 Des 00.00 WIB**; jendela submit **5 Des
00.00 → 6 Des 00.00 WIB** (24 jam). Setiap hari punya acceptance criteria;
"selesai" = kode tersedia + tes lulus + hasil nyata dicatat.

Jadwal di bawah merupakan rencana, bukan bukti verifikasi aturan panitia atau
izin jaringan. Status audit aktual: `REMEDIATION.md`; rilis belum diterima penuh.

## P0 — target kompetisi (langsung memengaruhi poin)

| Hari | Item | Acceptance criteria |
|---|---|---|
| 28 Nov (S-7) | Fondasi: DB+migrasi, auth/sesi, Tameng dasar (validasi URL, rate limit, header, kill switch), Rekam append-only, Kendali statistik dari DB | `pytest -q` hijau; statistik dashboard terbaca dari SQLite |
| 28 Nov (S-7) | Pipeline simulasi: jobs+checkpoint+retry+cancel+idempotensi; Sisir (fixture), Nalar hibrida, Bukti hash, Saring dedup kunci kompetisi | pipeline 24 fixture selesai tanpa duplikasi; rerun = hasil identik |
| 29 Nov (S-6) | Nalar: dataset sintetis ≥24, benchmark precision/recall/F1/FPR nyata; tuning aturan | angka di PERFORMA.md dari run; false positive kategori netral < 20% |
| 29 Nov (S-6) | Jelajah: impor CSV/TXT/JSON + manual + SourceGate; Sidik: antrean+klaim review | impor 500 URL <2 dtk; dua reviewer tidak melihat klaim sama |
| 30 Nov (S-5) | Lapor: draf, cek kelengkapan bukti, ekspor TXT/CSV/JSON, status internal vs resmi; Mata OCR (Tesseract) bila tersedia | ekspor memuat provenance+hash; OCR fixture memuat teks terbaca |
| 30 Nov (S-5) | Frontend inti (Vanilla JS): Kendali, daftar kandidat, detail, Sidik review, Bukti, Lapor | alur impor/review/ekspor jalan di browser; pager dan seluruh kontrol API belum diklaim tersedia |
| 1 Des (S-4) | Jejak (RDAP fixture), Jaring (cytoscape dasar), multi-pengguna tim (role+klaim) | relasi domain tampil dengan jenis+sumber+keyakinan |
| 2 Des (S-3) | E2E (Playwright), keamanan (SSRF guard tes, audit log), performa pipeline 100 kandidat | tes E2E hijau; 100 kandidat <10 menit |
| 3 Des (S-2) | **Bank kandidat nyata**: kurasi dari daftar resmi (BI/OJK/Komdigi) + manual → target ≥200 kandidat berlabel, semua lewat pipeline | 200 kandidat ter-pipeline, ≥80 lolos Nalar, bukti lengkap |
| 4 Des (S-1) | Bekukan kode; verifikasi ulang aturan 23.00; daftarkan tim 00.00; mode kompetisi diuji di DB terpisah | checklist kesiapan 100%; tidak ada perubahan kode setelah 4 Des 12.00 |
| 5–6 Des (H) | 24 jam kompetisi: ritme OPERASIONAL-TIM.md; target 20–40 entri unik | semua submit tercatat di Lapor + Rekam |

## P1 — penting (kualitas/keamanan, bila waktu memungkan)

- Ollama provider aktif + evaluasi Δakurasi vs aturan-only.
- Content-similarity Saring akhir (hash judul + SimHash ringan).
- Backup/restore SQLite otomatis (salinan berkala ke direktori terpisah).
- Mode kompetisi: konfigurasi jadwal resmi + pemisah data persiapan/kompetisi.

## P2 — jangka panjang (jangan ganggu P0)

- PostgreSQL, worker eksternal, GPU local, submit otomatis (hanya bila
  panitia mengizinkan), visualisasi lanjutan Jaring, mata OCR multi-bahasa.

## Aturan main pengembangan

1. Tidak ada fitur P0 selesai tanpa tes.
2. Tidak ada statistik/akurasi yang tidak berasal dari run.
3. Jaringan nyata & integrasi kompetisi tetap OFF sampai ketentuan diverifikasi (cek terakhir 4 Des 23.00).
4. Keputusan "skip item" dicatat di sini beserta alasannya.

## Log keputusan

- 28 Nov: urutan P0 ditetapkan; frontend setelah engine (prinsip: tampilan kemudian). Frontend inti masuk 30 Nov, bukan 28 Nov, agar engine teruji lebih dulu.
- 28 Nov audit: pertahankan Python/FastAPI + Vanilla JS; tanpa rebuild Next.js.
  Mata OCR dan Jaring tetap nama modul terencana, belum runnable. Jejak nyata
  belum live RDAP/TLS; Saring similarity baru exact title hash, bukan SimHash.
- 28 Nov audit: benchmark ulang 21 contoh tuning sintetis, bukan target >=24
  terpenuhi otomatis. AI eksternal dan bank kandidat nyata tidak diaktifkan.
- 28 Nov audit: backup/restore manual tersedia; otomatisasi backup bukan
  acceptance yang sudah dibuktikan. Heartbeat, browser E2E, dependency lock,
  review akhir dan archive masih menjadi gerbang rilis terbuka.
