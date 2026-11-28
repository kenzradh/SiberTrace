# Strategi Sumber Data (Jelajah)

## Prinsip

Sumber data = tempat **benih kandidat** (seed) datang. Sumber hanya boleh
digunakan bila (1) datanya publik/sah, (2) ketentuan penggunaan diperiksa, dan
(3) aktivasi **eksplisit** oleh pengguna. Tidak ada sumber dari kebocoran data,
akses ilegal, atau pelanggaran privasi.

## Desain adapter

```python
class SourceAdapter(Protocol):
    id: str
    nama: str
    ketentuan: str            # teks ketentuan penggunaan yang diperiksa
    tanggal_periksa_ketentuan: date | None
    batas: RateLimit          # req/menit, kuota harian
    enabled: bool             # default False

    def discover(self, params: dict) -> list[CandidateSeed]
```

`CandidateSeed`: `url`, `sumber_id`, `kategori_andaian` (opsional), `catatan`.
Setiap URL tercatat dengan **asal sumber** (kolom `candidates.source_id`).
Batas pemakaian dipaksa oleh `SourceGate` (counter harian per sumber).

## Kelas sumber

| Kelas | Contoh | Status | Catatan |
|---|---|---|---|
| Manual | input satu per satu di UI/API | aktif | tanpa jaringan |
| File | impor CSV/TXT/JSON | aktif | format: satu URL per baris atau objek `{"url": ..., "catatan": ...}` |
| Fixture | dataset sintetis | aktif | pengembangan/uji; semua data berlabel simulasi |
| Daftar publik resmi | daftar blokir Komdigi, daftar entitas pinjol ilegal BI/OJK, rilis pers | **siap-aktif** | cara aman saat ini: unduh dokumen → impor FileSource; scraping otomatis belum diverifikasi |
| Arsip web | web.archive.org (CDX API) | siap-aktif | rate limit + terms of use diperiksa sebelum aktivasi |
| CT logs | crt.sh | siap-aktif | data publik, rate limit moderat; penemuan subdomain domain target |
| WHOIS/RDAP | rdap.org per domain | siap-aktif | data per domain untuk Jejak, bukan mesin penemuan massal |

## Strategi operasional jelajah (fase kompetisi)

1. **Cari kandidat, jangan ubah target.** Jelajah hanya mengumpulkan tautan;
   interaksi dengan situs target adalah tugas Sisir (GET, dibatasi, tanpa form).
2. **Prioritas sumber**: daftar resmi (BI/OJK/Komdigi) → CT logs untuk
   subdomain domain yang sudah ada → daftar manual hasil penelusuran manusia.
3. **Pemisahan kategori**: berita/edukasi/kampanye adalah *konteks*, bukan
   kandidat entri (kecuali situs yang dipromosikan benar-benar situs
   berindikasi). Tandai dengan `kategori_andaian`.
4. **Kuota**: setiap sumber punya `kuota_harian` (default: 200); `SourceGate`
   menolak seed melebihi kuota dan mencatat kejadian di Rekam.
5. **Kualitas seed**: validasi URL + dedupe key sebelum masuk antrean; seed
   yang gagal validasi masuk daftar `ditolak_sumber` untuk ditinjau (bukan
   hilang).

## Larangan sumber

- Tidak ada data dari kebocoran, scraping API non-publik, atau login pihak ketiga.
- Tidak ada pengumpulan data pribadi (nama, email, telepon) sebagai input kandidat.
- Sumber yang mensyaratkan lisensi berbayar wajib disetujui sebelum aktivasi.
