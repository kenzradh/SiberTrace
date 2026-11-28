# Operasional Tim (4 orang)

## Struktur peran

| Peran | Fokus | Tool SiberTrace |
|---|---|---|
| **Komentator/Lead** | strategi entri, write-up, keputusan borderline | Kendali, Lapor |
| **Analis A** | kurasi kandidat, impor sumber, prioritas antrean | Jelajah, Saring |
| **Analis B** | review Sidik (pemeriksa), bukti, ekspor | Sidik, Bukti |
| **Operator** | submit manual di portal panitia, pencatatan status, jaga ritme | Lapor + browser |

Role aplikasi: `admin` (lead), `analyst` (A, B), `reviewer` (B bisa juga analyst), `operator` (submit + catatan). Minimal 2 akun di hari kompetisi.

## Pencegahan kerja ganda

- **Klaim antrean review**: kandidat di Sidik punya `claimed_by` + `claimed_until` (default 15 menit). UI/API hanya menampilkan klaim yang hidup; klaim kadaluarsa otomatis bebas.
- **Klaim submit**: Operator mengklaim kandidat `disetujui_dilaporkan` sebelum submit (`claimed_by` di Lapor), sehingga dua orang tidak submit entri sama.
- **Impor**: dedupe key unik di DB — impor ganda menghasilkan 0 baris baru (bukan error, dicatat di respons).
- Semua klaim dicatat di Rekam (siapa, kapan, apa).

## Ritme 24 jam kompetisi (00.00–24.00)

| Blok | Aktivitas |
|---|---|
| 00.00–01.00 | Buka jendela; submit batch 1 (antrean prioritas teratas, 10–15 entri); catat jam |
| 01.00–03.00 | Review batch 2 + submit; Operator rotasi tidur (blok 2) |
| 03.00–06.00 | Jendela "malam dalam" — entri path unik (peluang duplikat rendah); Analis B review |
| 06.00–08.00 | Rotasi tim; pantau status entri (jika UI panitia menunjukkan alasan tolak → catat) |
| 08.00–14.00 | Blok siang: submit batch 3–5; mulai draft write-up (arsitektur + hasil benchmark) |
| 14.00–20.00 | Batch 6–8; review entri borderline; perbaiki catatan bukti |
| 20.00–23.30 | Batch akhir; verifikasi semua `disetujui` sudah submit; cek duplikat internal |
| 23.30–24.00 | Penutupan: ekspor daftar final (TXT/JSON), catat semua submit + jam, simpan bukti |

## Disiplin data

- Tidak ada entri masuk Lapor tanpa: snapshot Bukti (hash) + review Sidik `disetujui`.
- Alasan penolakan (dari panitia) diimpor manual ke `reports.status_resmi`; **status internal** (Siding→disetujui) dan **status resmi** (Menunggu/Valid/Ditolak/Duplikat) adalah dua kolom terpisah.
- Keputusan borderline: keputusan Lead + 1 analis, dicatat di catatan Sidik (bukan di log).
- Semua aktivitas penting ada di Rekam; audit akhir (04.00) memverifikasi tidak ada kandidat `disetujui` yang tidak punya bukti.

## Cadangan kegagalan

- Browser/portal lambat: Operator lanjut ke entri berikutnya; entri tertunda kembali ke antrean `disetujui_dilaporan` (tidak hilang).
- Konflik klaim (dua orang mengira entri miliknya): DB menang — `claimed_by` terakhir + Rekam sebagai rujukan.
- API SiberTrace down di tengah kompetisi: pipeline bisa dijalankan ulang (idempoten); data di SQLite lokal tetap utuh.
