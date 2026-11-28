# SP-001 — verifikasi koordinator

- F-1 Verified: `test_integritas_teks_lebih_10k_hash_valid` gagal invalid sebelum fix; lulus setelah hash dihitung atas potongan tersimpan.
- F-2 Verified untuk bukti baru: `test_integritas_data_dir_relatif` gagal hilang sebelum fix; lulus setelah path snapshot baru disimpan absolut. Bukti lama tidak ditulis ulang otomatis; perlu pemeriksaan/migrasi terpisah.
- F-5 Rejected untuk klaim duplikat biasa intra-batch: `test_import_batch_same_dedupe_key_consistent` langsung lulus tanpa perubahan. Autoflush memungkinkan query menemukan kandidat sebelumnya. Cabang IntegrityError tetap rollback seluruh transaksi; kondisi konflik konkuren belum dibuktikan.
- F-3, F-4, F-6, F-7, F-8: Pending verifikasi. Review statis bukan bukti runtime.

Suite sesudah F-1/F-2: 33 lulus. Tes F-5 ditambahkan kemudian dan lulus terpisah. Perbaikan belum diterima lewat review silang RV-001.
