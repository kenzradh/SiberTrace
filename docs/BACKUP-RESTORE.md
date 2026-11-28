# Backup dan restore SQLite

Default tetap profil simulasi. Backup berisi data sensitif termasuk hash password dan sesi: jangan commit atau unggah ke GitHub. Direktori bukti harus dicadangkan terpisah dengan kontrol akses setara.

## Backup

`python3 -m sibertrace.backup backup`

Memakai API online SQLite, koneksi sumber read-only, nama timestamp mikrodetik. Target existing ditolak secara eksklusif; tidak ditimpa. Verifikasi `PRAGMA integrity_check` dan keberadaan tabel; ini bukan pembuktian integritas bukti atau kompatibilitas skema SiberTrace.

## Verifikasi

`python3 -m sibertrace.backup verify /path/backup.db`

Database kosong, file rusak, dan file hilang ditolak. Verifikasi tidak memodifikasi sumber.

## Restore

1. Hentikan aplikasi dan worker. Jangan restore ke database aktif.
2. Verifikasi backup; simpan salinan database lama beserta WAL/SHM dan bukti sebelum perubahan manual.
3. Restore ke **path baru** lewat Python:

```python
from sibertrace.backup import restore_db
restore_db('/path/backup.db', target='/path/restored.db')
```

4. Periksa data, versi migrasi, profil, izin filesystem, dan hash bukti sebelum mengganti konfigurasi operasional.

Restore tidak menimpa target existing, termasuk sumber sendiri. CLI `restore <backup>` hanya berhasil bila path DB profil belum ada. Tidak ada penghapusan otomatis file lama.

## Bukti pengujian PR-001

Sebelum: 3 tes gagal (overwrite guard backup/restore dan penerimaan DB kosong), 1 roundtrip lulus. Tes same-path sengaja tidak dijalankan sebelum guard karena berisiko hang.
Sesudah: seluruh 5 tes `sibertrace/tests/test_backup.py` lulus; seluruh suite 31 tes lulus pada putaran ini.
Residual: backup bukan arsip bukti; crash/I/O failure dapat meninggalkan target parsial. Jangan pakai file hasil gagal tanpa verifikasi. Tidak ada jaminan bahwa database non-SiberTrace bertabel akan ditolak.
