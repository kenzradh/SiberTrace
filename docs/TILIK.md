# Tilik — Deduplikasi, Prioritas, dan Antrean Kompetisi

Tilik bukan modul utama baru. Ia adalah lapisan lintas modul untuk menjawab satu
masalah kompetisi: **jangan menghabiskan kuota pada kandidat yang sama, dan
jangan menyebut sesuatu duplikat resmi tanpa keputusan panitia.**

Integrasi: Jelajah/Saring (kandidat + kunci dedup), Sidik (keputusan manusia),
Bukti (integritas), Lapor (laporan historis), Kendali (statistik), Tameng
(izin/role), Rekam (audit). Rintis, Lacak, Pantau, Mata, dan Operasi sekarang
punya modul sendiri; Tilik tetap lapisan deduplikasi/prioritas/antrean, bukan
modul ke-14 dan bukan pemilik bank kandidat kedua. `rintis_sync` di Tilik hanya
mendaftarkan kandidat lama yang belum punya rekaman, bukan menggantikan Rintis.

## Batas yang tidak dilanggar

- Tidak ada akses ke endpoint internal panitia, database peserta lain, atau akun
  peserta lain.
- Tidak ada submit otomatis. Tilik hanya mencatat pengiriman manual operator.
- Submit tidak pernah dipakai sebagai probing.
- Klaim Tilik hanya mengunci operator pada instalasi ini. Klaim tersebut tidak
  mengunci peserta lain pada server panitia dan bukan bukti kepemilikan laporan.
- Probabilitas/skor duplikasi adalah indikasi internal, bukan fakta. Status
  resmi tetap `BELUM DIKETAHUI` sampai hasil sah diimpor.
- Poin resmi tidak diprediksi. Poin hanya berasal dari hasil panitia.

## Status terpisah

Satu rekaman Tilik menyimpan enam status yang tidak saling menimpa:

| Field | Nilai |
|---|---|
| `status_investigasi` | `kandidat_baru`, `menunggu_investigasi`, `sedang_diperiksa`, `butuh_bukti_tambahan`, `menunggu_validasi_manusia`, `disetujui`, `ditolak`, `kandidat_cadangan`, `siap_dikirim` |
| `status_pengiriman` | `belum_dikirim`, `sedang_dikirim_operator`, `dikirim_manual`, `menunggu_hasil`, `pengiriman_gagal`, `pengiriman_tidak_pasti` |
| `status_duplikasi_internal` | `belum_diperiksa`, `unik`, `perlu_review`, `kemiripan_konten`, `duplikat_internal`, `duplikat_aturan_kompetisi` |
| `status_duplikasi_global` | `belum_diketahui`, `tidak_duplikat`, `duplikat` |
| `status_verifikasi_resmi` | `belum_diketahui`, `menunggu`, `valid`, `ditolak`, `duplikat` |
| `status_review` | `belum_direview`, `menunggu`, `disetujui`, `ditolak` |

`BELUM DIKETAHUI` bukan nilai kosong yang boleh ditebak. Tanpa impor resmi atau
API resmi yang diizinkan, status global dan verifikasi resmi tetap tidak diketahui.

## Lapisan deduplikasi

1. URL persis sama.
2. URL setelah normalisasi (`normalize_url`).
3. Kunci aturan kompetisi (`dedupe_key`; domain lowercase, `www`/query/fragment/
   trailing slash dibuang, path case-sensitive).
4. Pengiriman internal yang sudah tercatat.
5. Observasi lintas anggota pada instalasi yang sama.
6. Kemiripan konten memakai SimHash 64-bit, terpisah dari aturan kompetisi.
7. Laporan historis dan item laporan.
8. Pemeriksaan global resmi **hanya** lewat impor manual/CSV/JSON atau API yang
   dikonfigurasi dan diizinkan eksplisit.

Saring sudah menolak duplikat kunci sebelum kandidat dibuat. Tilik tetap
memeriksa lapisan lain untuk data lama, kemiripan konten, dan temuan lintas
anggota. SimHash tidak pernah dipakai sebagai putusan resmi.

Pemeriksaan duplikat memakai query SQL terindeks untuk URL persis, URL
ternormalisasi, dan kunci kompetisi; bukan lagi memindai seluruh tabel kandidat
di Python. Sidik konten disimpan di `TilikRecord.content_fingerprint` setelah
Sisir agar teks tidak dipindai berulang. Benchmark dedupe terpisah dari korelasi
ada di [PERFORMA](PERFORMA.md) dan `sibertrace/bench_korelasi.py`.

## Prioritas

Skor 0–100, disimpan bersama komponen dan bobotnya:

```text
risk 0.30 + evidence 0.20 + freshness 0.10 + relationship 0.10
+ review 0.15 + official 0.10 - duplicate_risk 0.05
```

Bobot dapat diubah lewat `SystemSetting` kunci `tilik.weights`. Komponen
disimpan di `priority_components`, sehingga keputusan bisa dijelaskan dan
diaudit. Poin resmi tidak memakai skor ini.

## Antrean

`investigasi`, `review_manusia`, `siap_kirim`, `cadangan`, `duplikat`, `ditolak`,
`menunggu_verifikasi`, `valid`.

Masuk `siap_kirim` memerlukan persetujuan manusia dan lolos pemeriksaan
integritas bukti. Ini bukan pengiriman; pengiriman tetap aksi manual terpisah.

## Klaim, idempotensi, dan kirim ganda

- Klaim memakai lease 15 menit dan `UPDATE ... WHERE` bersyarat.
- `idempotency_key` 8–64 karakter unik; pengulangan hasil yang sama
  mengembalikan event lama. Respons hanya menampilkan 8 karakter terakhir.
- Indeks unik parsial `uq_tilik_successful_send` menjamin maksimal satu event
  `kirim`/`terkirim` per kandidat, termasuk bila UI/retry mencoba lagi.
- Bukti diverifikasi ulang sebelum masuk `siap_kirim` dan sebelum mencatat hasil.
  Bukti berubah/hilang mencabut kelayakan, bukan diam-diam diloloskan.
- Konflik klaim/status mengembalikan 409; tidak ada penimpaan diam-diam.
- Respons baca tidak memuat identitas anggota; observasi lintas anggota hanya
  menampilkan jumlah anggota. ID pemegang klaim tetap ditampilkan untuk
  koordinasi operator, sedangkan ID mentah lain tetap di audit Rekam.
- Klaim, pengambilan cadangan, dan pencatatan hasil memakai update bersyarat
  yang memeriksa ulang persetujuan Sidik, status kandidat, duplikat, dan status
  resmi. Persetujuan yang dicabut di tengah proses langsung memblokir kirim.
- Hanya kandidat `disetujui_dilaporkan` yang boleh masuk antrean kirim, diklaim,
  atau diambil sebagai cadangan. `sudah_dilaporkan` bersifat terminal, tidak bisa dikirim ulang lewat Tilik,
  dan tidak dihitung sebagai siap kirim.
- Pengambilan cadangan mensyaratkan review dan kandidat sudah disetujui,
  melewati duplikat internal, memakai update bersyarat, dan memasang fence
  klaim. Review tidak pernah disetujui otomatis oleh pengambilan cadangan.

## Verifikasi resmi

Urutan yang didukung:

1. **Manual** — satu baris dengan URL, status resmi, status duplikasi, sumber,
   alasan, `external_ref`.
2. **CSV** — header wajib `url`; kolom dikenal saja; maksimal 2000 baris.
3. **JSON** — daftar hasil atau objek `results`.
4. **API resmi** — hanya bila admin mengisi `tilik.official_api`, memberi
   `izin.tilik_api` dengan `allowed_by`, profil/mode mengizinkan jaringan, dan
   kill switch jaringan terbuka. URL divalidasi lewat `fetch_guarded` (SSRF guard).

Tanpa salah satu jalur itu, tombol API dinonaktifkan dan UI menampilkan alasannya.
Setiap baris wajib menyebut `status_resmi` secara eksplisit; baris tanpa status
ditolak. Hasil `belum_diketahui` tetap dicatat sebagai pemeriksaan, tetapi tidak
menurunkan status resmi yang sudah diketahui. Saat memanggil API, URL kandidat
dan sumber resmi dipaksa dari konfigurasi, bukan dari respons pihak ketiga.
Data simulasi tidak boleh diimpor sebagai hasil resmi pada profil non-simulasi.
Impor tidak mengirim kandidat pengganti secara otomatis; kandidat cadangan hanya
disarankan.

`external_ref` unik per `(sumber, external_ref)`; duplikat dalam satu batch atau
antar-impor dengan hasil berbeda ditolak, sedangkan pengulangan hasil yang sama
dianggap idempoten. Status `status_duplikasi` yang tidak disebutkan tidak
dianggap `tidak_duplikat`; status global yang sudah diketahui tidak dihapus.

**Presedensi status:** duplikat internal yang keras (`duplikat_internal`,
`duplikat_aturan_kompetisi`) dan duplikat global tetap memblokir antrean, klaim,
cadangan, dan pengiriman walaupun impor resmi menyatakan `valid`. Hasil internal
tidak ditimpa diam-diam; operator harus menyelesaikan duplikat tersebut lebih
dulu. Sebaliknya, status resmi tidak menurunkan status internal. Status resmi
`ditolak` juga memblokir antrean siap kirim dan tidak dihitung sebagai siap kirim
di ringkasan.

## API dan izin

Semua route memerlukan sesi valid.

| Route | Permission |
|---|---|
| `GET /api/tilik/ringkasan`, `GET /api/tilik/records`, detail/riwayat, availability | `tilik:read` |
| `POST /api/tilik/rintis`, periksa, antrean, klaim, lepas, kirim, ambil cadangan | `tilik:manage` |
| `POST /api/tilik/official/import`, `.../official/check` | `tilik:official` |

Role: analyst/reviewer mendapat `tilik:read`; operator mendapat
`tilik:read`, `tilik:manage`, `tilik:official`; admin `*`. Frontend bukan batas
otorisasi.

## Simulator offline

```bash
python -m sibertrace.tilik_sim --n 120 --seed 7
```

Simulator membuat DB sementara berprofil `simulasi`, menjalankan Saring,
deduplikasi, prioritas, cadangan, klaim/kirim manual, impor resmi sintetis, dan
percobaan kirim ganda. Tidak ada jaringan dan tidak menyentuh DB profil nyata.
Dengan `--workdir`, simulator menolak direktori yang sudah berisi
`sibertrace_*.db` agar tidak menimpa data lama. Hasil benchmark aktual dicatat di
[HASIL-PENGUJIAN](../HASIL-PENGUJIAN.md).

## Tes

`sibertrace/tests/test_tilik.py` mencakup URL/normalisasi/kompetisi, kemiripan
konten, lintas anggota, laporan historis, bobot prioritas, klaim atomik dan
bersamaan, idempotensi, kirim ganda, status resmi tidak diketahui, API tidak
berizin, impor resmi, penolakan status implisit, status resmi tidak diturunkan,
cadangan yang tidak otomatis menyetujui review, ringkasan resmi eksklusif,
pemaksaan URL/sumber API, pemisahan simulasi, integritas bukti, cadangan,
serialisasi, pencabutan persetujuan setelah klaim, TOCTOU kirim final,
`external_ref` ganda dalam satu batch, presedensi duplikat internal atas status
`valid`, ringkasan `siap_dikirim` yang tidak menghitung kiriman selesai, kandidat
`sudah_dilaporkan` yang tidak bisa dikirim ulang, pembatalan kirim bila kandidat
berubah di tengah transaksi, dan status resmi `ditolak` yang tidak masuk siap kirim.
`test_tilik_sim.py` menguji simulator termasuk penolakan workdir berisi DB.
Matriks otorisasi memuat router Tilik.

## Sisa batas

- Uji race klaim bersamaan memakai dua sesi SQLite pada satu host; belum uji
  multi-host/PostgreSQL.
- API resmi belum diuji terhadap layanan panitia nyata; hanya gate dan parsing.
- Klaim instalasi ini tidak memberi hak apa pun pada server panitia.
- SimHash adalah heuristik; ambang 10 bit dapat berubah bila data nyata berbeda.
- Belum ada prediksi poin atau keputusan duplikat resmi otomatis.
