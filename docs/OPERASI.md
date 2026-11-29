# Operasi — satu pusat kendali

Operasi menjalankan urutan investigasi pada **satu bank kandidat**:

```text
Rintis → Impor → Saring → Sisir → Nalar → Mata → Jejak → Bukti
→ Lacak/Jaring → Pantau → Sidik/Tilik → Lapor
```

Tidak ada bank kandidat kedua, tidak ada mesin investigasi kedua, dan tidak ada
submit otomatis. Semua tahap memakai `Candidate`, `Investigation`, `Job`,
`Evidence`, `RiskScore`, `TilikRecord`, dan `Report` yang sama.

## Siklus

`POST /api/operasi` membuat `OperationRun` berstatus `draf` dengan config/limit.
Setiap `POST /api/operasi/{id}/siklus` menjalankan satu siklus:

1. Rintis memakai cursor `rintis_terakhir` dan `max_rintis_per_siklus`.
2. URL tambahan diimpor (maksimal 1000), melewati Saring.
3. Pipeline memproses kandidat baru hingga `max_kandidat_per_siklus`, dan kandidat terdaftar yang `updated_at` berubah diproses ulang. Versi attempt tersimpan sebelum kerja agar recovery tidak menggandakan antrean; perubahan sewaktu worker berjalan ditangkap siklus berikutnya.
4. Mata menganalisis snapshot HTML yang belum punya hasil visual.
5. Lacak menganalisis kandidat operasi yang berubah sejak analisis terakhir; membership dan statistik tetap per operasi walau bank Candidate bersama.
6. Pantau memeriksa target jatuh tempo.
7. `sidik_tilik_lapor` mencatat kesiapan Tilik: total, belum direview, siap
   dikirim, dan jumlah laporan. Tahap ini **tidak** menyetujui, mengirim, atau
   membuat laporan; keputusan tetap di Sidik/Tilik/Lapor oleh manusia.

Checkpoint (`siklus`, cursor per tahap, `terakhir`) dan statistik disimpan di
DB. `POST /api/operasi/{id}/status` menerima `berjalan`, `dijeda`, `dihentikan`,
`selesai`, atau `draf`; operasi selesai tidak dapat diubah lagi. Setiap tahap
memeriksa status jeda/henti sebelum lanjut.

## Batas

- Mode simulasi default. Rintis publik, fetch, dan AI jaringan tetap tunduk izin.
- `limits` dibatasi bilangan bulat 0..100000.
- Kegagalan tahap menandai operasi `gagal`, menyimpan error, dan menghentikan
  siklus; tidak ada retry diam-diam.
- Operasi bukan scheduler latar; UI/API memicu siklus eksplisit.

## API

| Route | Permission |
|---|---|
| `GET /api/operasi`, `/operasi/{id}` | `operasi:read` |
| `POST /api/operasi`, `/operasi/{id}/siklus`, `/operasi/{id}/status` | `operasi:manage` |

## Tes

`test_mata_operasi.py` membuat operasi, menjalankan siklus Rintis + pipeline +
Mata + Lacak + Pantau, memeriksa checkpoint, dan memastikan bank kandidat tetap
satu. Test juga mencakup impor mode nyata dan checkpoint yang bertahan saat
operasi dijeda.

Impor mengikuti profil: `simulasi` menandai kandidat sintetis, profil
investigasi/kompetisi mengimpor sebagai kandidat nyata. Checkpoint dan statistik
disimpan pada jeda maupun kegagalan, sehingga siklus berikutnya melanjutkan
offset terakhir.
