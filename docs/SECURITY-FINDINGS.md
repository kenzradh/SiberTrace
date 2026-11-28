# Temuan Keamanan — SiberTrace v0.2

Tanggal **2026-11-29**. Audit belum ditutup. Suite gabungan **916 passed in 62.89s** (Python 3.14 lokal); CI hijau `1ebc536` (run `46185604986`). E2E browser offline impor duplikat + buka kandidat terinvestigasi → review → ekspor PASS. Review independen snapshot Rintis/Lacak/Pantau/Operasi dijalankan; temuan penting diperbaiki dengan regresi. Residual rilis tetap tercatat.

“Direproduksi” memerlukan regresi/hasil koordinator; “hipotesis” hanya kandidat dari source review. Fix tersedia bukan acceptance seluruh ST selesai. Tidak ada klaim eksploitasi target nyata atau severity final.

| Area | Temuan / bukti | Status / residual |
|---|---|---|
| ST-001 | Timestamp/profil/mode/pencabutan/kill switch: [RV-004](../.agent/reviews/RV-004.md), [tes mode](../sibertrace/tests/test_mode_lock.py), tes API. | Nilai kill switch rusak tampil aktif (fail-closed) dan berregresi. Izin kini wajib `expires_at` belum lewat + `scope` mode; timestamp masa depan ditolak. Residual: deployment proxy/HTTPS. |
| ST-002 | Output dekompresi dibatasi; rasio byte aktual: [RV-003](../.agent/reviews/RV-003.md), [tes jaringan](../sibertrace/tests/test_network_limits.py), [tes breaker](../sibertrace/tests/test_network_breaker.py). | RED/GREEN tersedia. Fetch blocking lewat child dibunuh pada `max_total_seconds + 1 dtk`; breaker SQLite atomik lintas proses, belum lintas host/NFS. |
| ST-003 | Kontrak permission/auth: [tes security](../sibertrace/tests/test_security_controls.py), [matriks endpoint](../sibertrace/tests/test_authorization_matrix.py). | 98 guarded route: anonim/expired/role-denied 401/403; 240 kombinasi role-ditolak. Nama role bukan bukti grant. Residual: deployment final/proxy. |
| ST-004 | Hash teks/path: [RV-001](../.agent/reviews/RV-001.md), [tes pipeline](../sibertrace/tests/test_pipeline.py). Invalidasi: [tes laporan](../sibertrace/tests/test_report_controls.py). | Lifecycle diverifikasi suite; bukti lama tidak otomatis dimigrasi; filesystem TOCTOU tidak terbukti aman. |
| ST-005 | Approval/profil/claim/status/timestamp: tes laporan, [tes konkurensi](../sibertrace/tests/test_concurrency.py). | Anti-reopen, anti-downgrade sent, send claim terfence; kirim vs kirim 200/409, kirim vs tutup konsisten tanpa partial send. |
| ST-006 | Dua regresi konstruksi provider jaringan gagal sebelum guard: [koordinator](../.agent/coordinator/COMPLETION.md), tes pipeline, [E2E browser](../sibertrace/tests/browser_smoke.mjs). | Guard terverifikasi; E2E kompetisi offline PASS; tidak ada jaringan/provider nyata. |
| ST-007 | Origin skema/host/port dan malformed: tes security, [security.py](../sibertrace/security.py), [app.py](../sibertrace/app.py). | Cookie HTTPS Secure berregresi; E2E browser DOM text-only PASS. CSP bukan pengganti escaping; proxy belum diuji. |
| ST-008 | [RV-002](../.agent/reviews/RV-002.md), tes pipeline, [review fencing](../sibertrace/tests/test_review_fencing.py), [tes konkurensi](../sibertrace/tests/test_concurrency.py). | Heartbeat file mtime mencegah job hidup direbut; job basi requeue+finalisasi; impor/review multiproses satu pemenang. Residual: heartbeat lintas host; lease tidak membatalkan efek luar DB. |
| P1 impor | Konflik injected/savepoint: [RV-005](../.agent/reviews/RV-005.md), tes pipeline/sources/API, [konkurensi](../sibertrace/tests/test_concurrency.py). | Empat proses impor URL sama menghasilkan satu kandidat. Residual: IntegrityError masih dapat salah dilabeli dedupe; csv.reader/NUL. |
| P1 AI referensi | Kosong/palsu/prefix80+suffix palsu: koordinator, [tes evidence](../sibertrace/tests/test_ai_evidence.py). | Kutipan utuh/confidence menggating skor; kutipan cocok tidak membuktikan klasifikasi benar. |
| P1 AI budget/provider | [Tes budget](../sibertrace/tests/test_ai_budget.py), [provider](../sibertrace/tests/test_ai_providers.py). | Reservasi thread+spawn, ledger per profil, double-charge fix; provider eksternal tidak diuji, continuity restore belum. |
| P1 backup | Overwrite/DB kosong/ledger sidecar: [PR-001](../.agent/tasks/PR-001.md), [tes backup](../sibertrace/tests/test_backup.py). | Guard diterima; staging `.partial` + fsync + hard-link publish rollback tanpa target parsial. Residual: kompatibilitas DB asing dan backup bukti. |
| Phase 2 state | Rintis item gagal + resume CAS, Pantau `run_due` CAS, Lacak review reset: [tes Rintis/Lacak/Pantau](../sibertrace/tests/test_rintis_lacak_pantau.py). | Empat regresi lulus; kegagalan item tidak lagi mengunci run, dua pemanggil tidak memproses run/watch yang sama, review manusia tidak berubah diam-diam. |
| P1 AI provider center | Kunci API terenkripsi terpisah dari DB, URL divalidasi, egress terpisah dari crawler, routing/fallback, Playground/bandingkan: [tes provider center](../sibertrace/tests/test_ai_provider_center.py), [ai_secrets.py](../sibertrace/ai_secrets.py), [ai_providers.py](../sibertrace/ai_providers.py). | Mock/offline lulus; kunci tidak terbaca gagal-aman; provider nyata tidak diuji sehingga tidak ada klaim koneksi/akurasi eksternal. Budget per provider belum menjadi penegak terpisah. |

## Hipotesis review umum

[Review source-only yang dicatat koordinator](../.agent/coordinator/COMPLETION.md) mengajukan simulasi memanggil AI, budget tanpa reservasi, referensi tidak menggating skor, ekspor tidak mencabut approval, reopen kehilangan unique claim, reviewer mutation tanpa fencing, recovery read-then-write dan CSRF tanpa skema.

Guard simulasi, kutipan palsu, lifecycle, CSRF dan reviewer fencing kini dilaporkan diverifikasi koordinator, hanya untuk skenario regresi terkait. Budget/recovery dan race lain memerlukan penerimaan akhir. Jangan mengubah seluruh daftar menjadi temuan terkonfirmasi atau menutup semuanya karena source berubah.

## Pending

Breaker lintas host/NFS, heartbeat lintas host, dan continuity billing provider AI belum selesai. Deployment proxy/HTTPS, upgrade dependency drift, verifikasi ulang reviewer atas perbaikan, dan verifikasi release workflow belum; CI GitHub Actions hijau `1ebc536` dan suite gabungan 914 lulus. Benchmark sintetis dituning tidak membuktikan akurasi dunia nyata; Mata/Jaring berjalan offline, OCR dan korelasi eksternal tetap terkunci.

[Remediasi](REMEDIATION.md) memisahkan fix tersedia dan acceptance tersisa. [Backup/restore](BACKUP-RESTORE.md) tetap prosedur pemulihan proyek.
