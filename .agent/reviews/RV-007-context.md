# RV-007 — briefing konteks awal

Tanggal: 2026-11-29. Sumber: catatan koordinator dan review terdahulu di worktree ini. Tidak ada berkas `MEMORY.md`/engagement brain eksternal yang tersedia di workspace; konteks ini hanya mencatat bukti lokal yang dibaca. Belum ada perubahan kode atau pengujian pada tugas RV-007.

## Konteks tugas

- RV-007 terkait kerja performa SiberTrace; baseline saat ini pada catatan koordinasi ialah snapshot `0d4175f` dan parent `86cb036` (lihat `.agent/reviews/RV-006.md`). Cocokkan HEAD/diff RV-007 sendiri sebelum membuat klaim; jangan anggap catatan lama otomatis sesuai branch terbaru.
- Batas proyek tetap: mode simulasi default, fixture lokal/offline; jangan nyalakan crawling/provider AI/jaringan aplikasi nyata. Review read-only kecuali instruksi tugas eksplisit mengubah batas.
- Status RV-007: belum ada berkas review atau hasil uji RV-007 yang ditemukan. Temuan spesifik tugas belum dapat dinilai.

## Temuan performa terdahulu yang relevan

- RV-006 F6: sebelumnya `lacak.analyze` memuat semua kandidat sekaligus; dokumen mengklaim batching tanpa implementasi, benchmark 100k memakai sekitar 777 MB RSS. Temuan itu **sudah diperbaiki dan diverifikasi** pada `0d4175f`: keyset batch 2.000 (`lacak.py`, `LACAK_BATCH_SIZE = 2000`), profil blokir dimuat sekali. Jangan laporkan lagi sebagai bug terbuka tanpa bukti regresi di diff RV-007.
- Catatan pengukuran yang dipublikasikan di `docs/PERFORMA.md` (sintetis, bukan SLA): benchmark korelasi 100k = seed 21,58 s, dedupe 3,368 s, korelasi 6,647 s, 18.000 pasangan, RSS proses 776,7 MB, DB 81,43 MB. Dokumen menegaskan RSS tinggi mencakup seed dan SQLAlchemy identity map; bukan RSS analisis Lacak saja.
- Skala impor/API tercatat di `docs/PERFORMA.md`: 100k impor 168,12 s, dedupe ulang 16,65 s, DB 112,78 MB, RSS 120,5 MB; `/api/kendali/summary` 121,6 ms. Versi agregasi SQL menggantikan pengambilan seluruh rekaman Python yang pernah mencapai 16.734 ms. Satu run lokal; bukan SLA.
- Startup terukur: DB baru 1,62 s / 118,0 MB; DB seed 0,78 s / 114,3 MB. Benchmark klasifikasi 0,82 s / 111,1 MB, fixture sudah dipakai tuning; bukan held-out atau akurasi produksi.
- Reviewer RV-006 mereproduksi benchmark 100k dengan nilai dekat: 22,28 s seed, 3,348 s dedupe, 6,785 s korelasi, RSS 777,1 MB. Angka beda sedikit antar-run, konsisten dengan variasi mesin.

## Vektor exhausted / residual, jangan ulang tanpa alasan

- Pengukuran benchmark 100k sudah direproduksi beberapa kali dan hasil dipublikasikan; pengulangan penuh hanya perlu bila RV-007 mengubah jalur terkait atau ada regresi terukur. Jangan menyamakan angka seed/proses benchmark dengan biaya analisis Lacak saja.
- Keyset batching F6 sudah diverifikasi independen, tetapi reviewer catat query `IN (...)` untuk ID blokir dapat melampaui limit bind SQLite 32.766 bila blokir mendekati total. Benchmark terdahulu memakai 1.000 ID blokir; belum membuktikan batas ekstrem. Status: residual terbatas, belum diuji pada skala ekstrem; follow-up relevan bila pekerjaan RV-007 menyentuh filtering/batching.
- Tidak ada catatan WAF/network target: ini review software lokal, pengujian terdahulu offline.

## Residual teknis relevan dari engagement

- `.agent/coordinator/COMPLETION.md` menyatakan masih ada batas lain yang bukan bukti masalah performa spesifik: deadline blocking belum ketat, breaker lintas host/NFS belum diverifikasi, heartbeat lintas host belum, E2E UI penuh belum, dependency lock/fresh resolver belum. Jangan memperluas RV-007 ke area ini kecuali task meminta.
- RV-006 residual F7/F9: DNS pinning provider dan klaim atomik Operasi/`run_due`; bukan temuan performa, jangan duplikasi sebagai performance issue.

## Panduan verifikasi RV-007

- Ambil baseline dan kandidat dari commit/diff RV-007 aktual; catat command, versi Python/DB, fixture, jumlah data, waktu/RSS, exit code, artefak bukti. Bedakan benchmark sintetis/tuning dari held-out dan produksi.
- Fokus pada perubahan RV-007 dan bandingkan biaya sebelum/sesudah dengan setup sama. Jangan klaim regresi dari variasi run kecil atau tanpa reproduksi.
- Belum ada bukti bahwa RV-007 memperbaiki atau merusak performa; temuan dan exhausted vector tugas ini masih belum ditentukan.

## Koordinator RV-007 (2026-11-29)

- Worktree kerja: `/home/rooft26/.local/share/opencode/worktree/3122bb/sibertrace-rv007`, branch `agent-01/rv007`, basis `06131d8` (ancestor baseline audit). Rust/Cargo/Go tidak ada pada PATH utama; compile gates perlu toolchain yang benar-benar tersedia, bukan diklaim lulus.
- Repro ST-010: `PYTHONPATH=. pytest sibertrace/tests/test_mata_operasi.py::test_mata_payload_besar_hash_sesuai_konten_tersimpan -q` gagal pada HEAD. Sintetis `<title>` 20.000 karakter menghasilkan JSON payload terpotong 12.000 byte; `json.loads` memberi `JSONDecodeError: Unterminated string`; hash dihitung atas payload utuh yang berbeda dari byte tersimpan.
- Repro pertama salah urutan assertion karena batas 12.000 diuji sebelum JSON/hash, lalu diperbaiki supaya tes gagal pada parseability; kedua repro menegaskan invalid JSON. Belum ada kode produksi berubah.


## Verified update — 2026-11-29

- RV-007 baseline: repository `HEAD=06131d8`; audit baseline `e4b2880` is ancestor. Evidence ledger: `docs/security/RV-007.md`.
- ST-010 oversized JSON payload reproduced and fixed; test uses oversized JSON input and checks stored bytes/hash consistency.
- ST-009 reproduced; separate typed official-block status and migration implemented.
- ST-011 reproduced with mocked failed Rintis; failure now propagates as Operasi failure.
- ST-012 zero limits fixed.
- ST-015 remains **unaccepted**: DNS pinning not accepted; external-network/provider testing remains locked. No live network validation performed.
- Full `pytest` suite passes, observed; exact count/output not recorded here. Rust/Go compilers absent from `PATH`, so those compile gates remain unverified.
- No code changes in this knowledge update.
