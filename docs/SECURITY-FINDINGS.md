# Temuan Keamanan — SiberTrace v0.2

Tanggal **2026-11-29**. Audit belum ditutup. Suite snapshot ini **889 passed in 54.60s** pada 2026-11-29, bukan hasil eksekusi dokumentasi ini. Review independen snapshot `86cb036` selesai ([RV-006](../.agent/reviews/RV-006.md)): tanpa Critical/High, enam Medium dan enam Low. Enam Medium diperbaiki dan diverifikasi ulang reviewer independen pada `0d4175f` (F1–F6 `VERIFIED`, tanpa regresi runtime baru). Sisa Low dan residual rilis tetap tercatat.

“Direproduksi” memerlukan regresi/hasil koordinator; “hipotesis” hanya kandidat dari source review. Fix tersedia bukan acceptance seluruh ST selesai. Tidak ada klaim eksploitasi target nyata atau severity final.

| Area | Temuan / bukti | Status / residual |
|---|---|---|
| ST-001 | Timestamp/profil/mode/pencabutan/kill switch: [RV-004](../.agent/reviews/RV-004.md), [tes mode](../sibertrace/tests/test_mode_lock.py), tes API. | Nilai kill switch rusak tampil aktif (fail-closed) dan berregresi. Expiry/scope izin berjangka belum ditutup. |
| ST-002 | Output dekompresi dibatasi; rasio byte aktual: [RV-003](../.agent/reviews/RV-003.md), [tes jaringan](../sibertrace/tests/test_network_limits.py), [tes breaker](../sibertrace/tests/test_network_breaker.py). | RED/GREEN tersedia. DNS/read blocking tidak terputus deadline kooperatif; breaker SQLite atomik lintas proses, belum lintas host/NFS. |
| ST-003 | Kontrak permission/auth: [tes security](../sibertrace/tests/test_security_controls.py), [matriks endpoint](../sibertrace/tests/test_authorization_matrix.py). | 98 guarded route: anonim/expired/role-denied 401/403; 240 kombinasi role-ditolak. Nama role bukan bukti grant. |
| ST-004 | Hash teks/path: [RV-001](../.agent/reviews/RV-001.md), [tes pipeline](../sibertrace/tests/test_pipeline.py). Invalidasi: [tes laporan](../sibertrace/tests/test_report_controls.py). | Lifecycle diverifikasi suite; bukti lama tidak otomatis dimigrasi; filesystem TOCTOU tidak terbukti aman. |
| ST-005 | Approval/profil/claim/status/timestamp: tes laporan. | Anti-reopen, anti-downgrade sent, send claim terfence. Race lintas sesi penutupan belum dibuktikan. |
| ST-006 | Dua regresi konstruksi provider jaringan gagal sebelum guard: [koordinator](../.agent/coordinator/COMPLETION.md), tes pipeline. | Guard terverifikasi pada skenario ini; tidak ada jaringan nyata. |
| ST-007 | Origin skema/host/port dan malformed: tes security, [security.py](../sibertrace/security.py), [app.py](../sibertrace/app.py). | Cookie HTTPS Secure berregresi; browser smoke DOM text-only PASS. CSP bukan pengganti escaping; proxy belum diuji. |
| ST-008 | [RV-002](../.agent/reviews/RV-002.md), tes pipeline, [review fencing](../sibertrace/tests/test_review_fencing.py). | Heartbeat file mtime mencegah job hidup direbut; job basi requeue+finalisasi; claim multiproses. Heartbeat lintas host belum. Lease tidak membatalkan efek luar DB. |
| P1 impor | Konflik injected/savepoint: [RV-005](../.agent/reviews/RV-005.md), tes pipeline/sources/API. | Regresi tersedia; bukan writer simultan. IntegrityError masih dapat salah dilabeli dedupe. |
| P1 AI referensi | Kosong/palsu/prefix80+suffix palsu: koordinator, [tes evidence](../sibertrace/tests/test_ai_evidence.py). | Kutipan utuh/confidence menggating skor; kutipan cocok tidak membuktikan klasifikasi benar. |
| P1 AI budget/provider | [Tes budget](../sibertrace/tests/test_ai_budget.py), [provider](../sibertrace/tests/test_ai_providers.py). | Reservasi thread+spawn, ledger per profil, double-charge fix; provider eksternal tidak diuji, continuity restore belum. |
| P1 backup | Overwrite/DB kosong/ledger sidecar: [PR-001](../.agent/tasks/PR-001.md), [tes backup](../sibertrace/tests/test_backup.py). | Guard diterima; file parsial saat I/O failure, kompatibilitas DB dan backup bukti tetap residual. |
| P1 AI provider center | Kunci API terenkripsi terpisah dari DB, URL divalidasi, egress terpisah dari crawler, routing/fallback, Playground/bandingkan: [tes provider center](../sibertrace/tests/test_ai_provider_center.py), [ai_secrets.py](../sibertrace/ai_secrets.py), [ai_providers.py](../sibertrace/ai_providers.py). | Tes mock/offline lulus; kunci tidak terbaca gagal-aman; error transport kini dipetakan `timeout`/`gagal`; provider nyata tidak diuji sehingga tidak ada klaim koneksi/akurasi eksternal. DNS belum di-pin ke IP yang divalidasi (Low). |
| RV-006 Medium | [Review independen](../.agent/reviews/RV-006.md): unlock `public_mirror`/kuota salah label, host-only Pantau, impor Operasi mode nyata, checkpoint jeda, review Lacak usang, batch Lacak. | Semua enam direproduksi reviewer, diperbaiki, dan diverifikasi ulang pada `0d4175f` (F1–F6 `VERIFIED`); regresi lulus. |
| RV-006 Low | Egress DNS rebinding, hitungan UI Pantau, klaim atomik Operasi/Pantau, isolasi tes AI, drift otorisasi, error transport provider. | UI, isolasi tes, drift otorisasi, dan error transport diperbaiki. Verifikasi ulang: `Source rintis_public` lama belum di-backfill, oracle F10 masih salinan `ROLE_PERMS`, bind ID F6 dekat batas SQLite. DNS pinning dan klaim atomik lintas proses tetap residual. |

## Hipotesis review umum

[Review source-only yang dicatat koordinator](../.agent/coordinator/COMPLETION.md) mengajukan simulasi memanggil AI, budget tanpa reservasi, referensi tidak menggating skor, ekspor tidak mencabut approval, reopen kehilangan unique claim, reviewer mutation tanpa fencing, recovery read-then-write dan CSRF tanpa skema.

Guard simulasi, kutipan palsu, lifecycle, CSRF dan reviewer fencing kini dilaporkan diverifikasi koordinator, hanya untuk skenario regresi terkait. Budget/recovery dan race lain memerlukan penerimaan akhir. Jangan mengubah seluruh daftar menjadi temuan terkonfirmasi atau menutup semuanya karena source berubah.

## Pending

Strict timeout langsung, breaker lintas host/NFS, heartbeat lintas host dan continuity billing provider AI belum selesai. DNS provider belum di-pin ke IP tervalidasi, dan klaim siklus Operasi/`run_due` Pantau belum atomik lintas proses. `Source rintis_public` pada instalasi lama belum di-backfill; oracle least-privilege F10 masih salinan kebijakan produksi; bind ID F6 dapat melewati batas parameter SQLite untuk set blokir mendekati total (ketiganya Low). E2E UI impor→review→ekspor penuh, instalasi lock/resolver bersih dan verifikasi release workflow belum; CI GitHub Actions commit `0d4175f` hijau. Benchmark sintetis dituning tidak membuktikan akurasi dunia nyata; benchmark 100k diverifikasi manual, bukan CI. Mata/Jaring sudah diimplementasikan offline, tetapi OCR dan korelasi eksternal tetap terkunci.

[Remediasi](REMEDIATION.md) memisahkan fix tersedia dan acceptance tersisa. [Backup/restore](BACKUP-RESTORE.md) tetap prosedur pemulihan proyek.
