# Backup dan restore SQLite

Default tetap profil simulasi. Backup berisi data sensitif termasuk hash password dan sesi: jangan commit atau unggah ke GitHub. Direktori bukti harus dicadangkan terpisah dengan kontrol akses setara.

## Backup

`python3 -m sibertrace.backup backup`

Memakai API online SQLite, koneksi sumber read-only, nama timestamp mikrodetik. Target existing ditolak secara eksklusif; tidak ditimpa. Backup menulis ke berkas `.partial` di direktori target, `fsync`, lalu publish dengan hard link tanpa menimpa; crash sebelum publish tidak meninggalkan berkas di path final. Verifikasi `PRAGMA integrity_check` dan keberadaan tabel; ini bukan pembuktian integritas bukti atau kompatibilitas skema SiberTrace.

Bila ledger budget AI ada, backup menyalinnya sebagai sidecar dengan guard eksklusif
yang sama dan verifikasi integritas. Path sidecar mengganti suffix DB, bukan menambah:
`sibertrace_simulasi.db` → `sibertrace_simulasi.ai-budget.sqlite3` (nama backup sama).
Restore memverifikasi ledger sebelum menulis, lalu memulihkannya ke samping DB target;
backup lama tanpa sidecar tetap valid. Ledger berisi pemakaian token harian, jadi
jangan pisahkan dari backup DB.

Kunci enkripsi provider AI (`secret.key`) sengaja **tidak** disertakan dalam backup
database. Tanpa kunci itu kolom `api_key_enc` tidak dapat didekripsi dan aplikasi
melaporkan `kunci_tidak_terbaca`; API key harus dipasang ulang lewat
Pengaturan → AI. Bila memakai `SIBERTRACE_SECRET_KEY`, kunci hidup di environment
dan harus dipulihkan bersama konfigurasi deployment, bukan dari backup DB.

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

Restore tidak menimpa target existing, termasuk sumber sendiri dan ledger AI sidecar.
CLI `restore <backup>` hanya berhasil bila path DB profil belum ada. Tidak ada
penghapusan otomatis file lama. Preflight memakai `lexists`, jadi symlink menggantung
juga dianggap bentrok; kedua target dicek sebelum DB ditulis agar restore tidak
berhenti setengah jalan. Ledger target yang tertinggal ditolak walau backup tidak
punya sidecar, supaya penghitung budget lama tidak tercampur.

## Bukti pengujian

Sebelum: 3 tes gagal (overwrite guard backup/restore dan penerimaan DB kosong), 1 roundtrip lulus. Ledger AI sidecar belum ikut backup/restore.
Sesudah: 15 tes `sibertrace/tests/test_backup.py` lulus, termasuk roundtrip ledger, backup lama tanpa sidecar, penolakan ledger korup sebelum target ditulis, symlink menggantung pada backup/restore, ledger target tertinggal, serta rollback saat penyalinan atau publish gagal (tidak ada target/partial tertinggal). Seluruh suite tercatat di `HASIL-PENGUJIAN.md`.
Residual: backup bukan arsip bukti dan tidak menjamin kompatibilitas skema asing. Jangan pakai file hasil gagal tanpa verifikasi. Tidak ada jaminan bahwa database non-SiberTrace bertabel akan ditolak.
