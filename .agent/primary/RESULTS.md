# Hasil Agent 01

PR-001: 3 kegagalan direproduksi sebelum perbaikan, roundtrip sudah lulus.
Sesudah perubahan: `python3 -m pytest -q` menghasilkan 31 tes lulus; `node --check frontend/app.js` lulus.
Backup/restore tidak menimpa target existing, DB kosong ditolak, sumber read-only.
Status Review Required: menunggu review silang spesialis sebelum integrasi/push.

Update RV-001: PASS statis dari Agent 02. Koordinator menambahkan 2 regresi integritas dan 1 regresi duplikat biasa; suite terakhir 34 tes lulus. F-1/F-2 gagal sebelum fix lalu lulus. F-5 biasa sudah lulus tanpa fix. Lihat `.agent/reviews/RV-001.md` untuk keterbatasan dan koreksi review.

PR-003/RV-002: empat kasus awal gagal sebelum fix, lulus sesudah; tambah expiry/recovery dan dua kasus owner pengganti masih berjalan. Hasil akhir 41 tes lulus. Fencing transaksi tidak menjamin rollback efek filesystem/jaringan; ST-008 tetap terbuka.
