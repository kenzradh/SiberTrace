# SP-001 — review audit independen

Tujuan: temukan gap nyata ST-001..ST-008 pada kode sendiri, bukan target pihak ketiga.
Konteks: baseline `5ad579b`; implementasi hardening sudah ada tetapi belum punya regresi lengkap.
Lokasi: `sibertrace/mode_lock.py`, `ssrf.py`, `security.py`, `pipeline.py`, `integritas.py`, `sidik.py`, `api.py`, `models.py`, migrasi 0002.
Batasan: baca file relevan saja; jangan membaca konfigurasi global, kredensial, database, atau folder lain. Jangan mengedit kode aplikasi. Jangan menjalankan kode proyek. Jangan merge/push. Tulis hanya `.agent/specialist/STATUS.md`, `RESULTS.md`, `FINDINGS.md`, `.agent/handoffs/SP-001.md`. Commit hanya file milikmu, bila bisa.
Acceptance: maksimal 8 temuan konkret, file+baris, alur reproduksi lokal konseptual, dampak, solusi minimal, nama regresi yang dibutuhkan. Bedakan terbukti statis dengan hipotesis. Jangan klaim tes lulus.
Tes diperlukan: usulkan tes offline untuk tiap temuan; eksekusi nanti oleh koordinator setelah review.
Format: Markdown ringkas; tulis ID tugas, status Review Required atau Blocked, daftar perubahan, tes yang tidak dijalankan, residual risk. Target respons <= 2500 kata. Tanpa subagent tambahan.
