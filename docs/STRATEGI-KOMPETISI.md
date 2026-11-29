# Strategi Kompetisi IMPHNEN — Hackathon Berantas Web Ilegal (24 jam)

## Fakta aturan (diverifikasi 2026-11-28 dari imphnen.dev)

| Fakta | Keterangan |
|---|---|
| Skor | 1 entri valid & non-duplikat = 1 poin. Hanya panitia yang menentukan. |
| Batas entri | URL HTTP(S), tanpa port/kredensial, bukan IP/localhost, ≤300 karakter |
| Dedup | Abaikan skema/`www`/kapitalisasi domain/query/fragmen/miring akhir; **path peka huruf besar-kecil**; subdomain berbeda = entri berbeda |
| Klaim | Link yang Menunggu/Valid dipegang; yang terlambat otomatis Duplikat |
| Jendela submit | Sab 5 Des 00.00 → Min 6 Des 00.00 WIB (24 jam) |
| Batas pendaftaran tim | 4 Des 00.00 WIB; max 4 orang |
| Write-up | 3 tim terbaik wajib menyetorkan write-up setelah pengumuman |

**Belum jelas (jangan diasumsikan):** API/endpoint submit, limit batch per submit, definisi kategori "ilegal", ketentuan penggunaan AI/vendor, aturan retensi bukti, cara melihat alasan penolakan secara programatik.

## Strategi utama

1. **Kuantitas unik > kualitas visual.** Setiap jam di jendela submit = peluang entri. Siapkan antrean kandidat ≥5× target poin sebelum 5 Des.
2. **Prioritas: entri yang belum diklaim.** Tidak ada cara resmi melihat klaim tim lain sebelum submit → strategi: submit entri dengan potensi duplikat rendah lebih dulu (path/subdomain yang khas), bukan homepage generik.
3. **Kualitas bukti internal tetap wajib** (Sisir+Nalar+Bukti) karena: (a) membantu tim memilih entri yang kuat saat kuota waktu terbatas; (b) write-up juara membutuhkan dokumentasi; (c) melindungi dari penolakan.
4. **Target realistis**: 20–40 entri unik/24 jam (1 entri/2–6 menit termasuk review manusia). Review manusia adalah bottleneck — gunakan dua orang bergantian, antrean terprioritas.
5. **Jendela malam (00.00–06.00)**: kompetisi baru mulai; entri dengan path unik (mis. `/daftar`, `/agen`, subdomain bahasa) cenderung belum diklaim.
6. **Jaga ritme**: review 10 menit → submit 5 menit → rotasi. Catat semua submit di Lapor (status internal `dikirim_manual`, jam, oleh siapa) untuk write-up.

## Penghindaran duplikat (internal)

- Kunci dedup kompetisi di setiap kandidat; impor otomatis menolak kunci duplikat (kecuali sumber berizin eksplisit).
- Pantau "jam klaim" jika UI panitia menampilkan; jangan re-submit link yang sudah Ditolak kecuali alasan penolakan bisa diperbaiki.
- Variasi path/subdomain hanya jika benar-benar entri berbeda — bukan trik poin (aturan larangan manipulasi).

## Risiko & mitigasi

| Risiko | Mitigasi |
|---|---|
| Submit manual lambat (1–3 menit/entri via browser) | Persiapan penuh; 2 penguat; template salin-tempel dari ekspor Lapor |
| Link diklaim tim lain | Saring akhir sesaat sebelum submit; prioritas path unik |
| Penolakan kategori | Nalar menandai kategori; review fokus pada kategori kuat (judol paling sesuai tema). Skor AI/kemiripan bukan putusan hukum dan tidak mengubah status otomatis. |
| Situs mati saat dinilai | Simpan bukti snapshot; tulis status dalam catatan laporan |
| Jadwal bergeser | Cek ulang halaman aturan 4 Des 23.00 WIB; mode kompetisi tetap terkunci sampai verifikasi |

## Write-up (juara 3 besar)

Siapkan sejak hari pertama: arsitektur, alur pipeline, dataset sintetis, hasil benchmark (precision/recall/F1), contoh entri + bukti, keputusan keamanan (SSRF guard, dedup sesuai aturan, persetujuan manusia). Semua angka dari hasil uji nyata — tidak ada angka yang dikarang.
