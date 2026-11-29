# Agent 05 NALAR — handoff awal

## Baseline

- Commit diperiksa: `a98543f2fd38a329c46bf8def64d4dfb91434f58` (`main`, 2026-11-29).
- Worktree terisolasi: branch lokal `agent-05/nalar`, direktori worktree bernama `agent-05-nalar`.
- Working tree utama memiliki artefak untracked `scan/`, `sweep/`, dan laporan scan; tidak disentuh.
- `PR #1` belum dapat diambil: GitHub API rate limit. `.agent/reviews/` berisi RV-001..RV-006; `.agent/coordinator/` tidak mencatat RV-007 maupun Agent 05. Jangan menyimpulkan PR/RV status.

## Inventory intelligence

- `sibertrace/nalar.py`: aturan kata/frasa, konteks, heuristik transaksional/editorial, bukti berbasis status HTTP + panjang teks; komponen dibobot menjadi satu `total` 0–100. Nilai itu skor indikasi, bukan probabilitas terkalibrasi. `evidence_ref` berupa snippet teks, bukan FK `Evidence.id`.
- AI classifier opsional: adjustment ±10; syarat confidence dan kutipan utuh yang cocok dengan teks. Masih bukan bukti/legal decision.
- `sibertrace/lacak.py`: memisah `relationship_score`, `risk_score`, `evidence_score`; nama/host dikelompokkan `identitas`, konten/judul `konten`, visual, provenance. `relationship_score` menjumlahkan bobot sinyal sehingga beberapa sinyal terkait dalam kelompok bisa menaikkan skor. `risk_score` memasukkan `official=1.0` karena sisi sumber dipilih dari `blocked_ids`; maknanya harus dibatasi ke sumber pembanding, bukan status kandidat sasaran.
- `sibertrace/mata.py`: analisis HTML lokal, SimHash struktur/warna/teks; OCR tidak tersedia, bukan OCR piksel.
- `sibertrace/tilik.py`: prioritas komposit versi `v1` dengan komponen eksplisit, bobot tersimpan; status resmi dan review tetap terpisah. Ini antrean, bukan keyakinan/legalitas.
- `Rintis`: fixture default; public mirror lokal terkunci butuh izin/lisensi. `Pantau`: memakai pipeline/izin yang sama, mode simulasi default. `Jejak`: stage pipeline; hasil detail mengikuti sumber Sisir dan RiskScore. `Bukti`: hash/integritas Evidence model. `Jaring`: graph turunan dari relasi Lacak; bukan knowledge graph umum.
- AI Provider Center: `ai.routes` primary/fallback per tugas, katalog model/capability, mock saat simulasi, gate egress terpisah, budget harian global. Belum bukti budget per-provider; provider nyata tidak diaktifkan.
- Schema sudah punya `Source`, `Evidence`, `ScanResult`, `DomainFact`, `RiskScore`, `Review`, Tilik history. Tidak ada schema diubah oleh Agent 05.

## Benchmark audit awal

- `sibertrace/tests/test_benchmark.py` hanya menguji determinisme, bukan metrik.
- `sibertrace/bench.py` menghitung P/R/F1/FPR/FNR tetapi memakai dataset fixture utama; detail URL disertakan. Handoff PR-001 menyebut data sintetis kecil dan tuning/eval pernah dipakai untuk tuning, bukan held-out murni.
- Dataset aktual: `sites.json` 26 entri (14 ilegal, 10 legal, mati/error 2); `eval_sites.json` 20 entri (7 ilegal, 13 legal). Konten dan domain `.example` sintetis; ukuran tidak membuktikan generalisasi. Belum ada pemisahan train/dev/validation/holdout berdasarkan domain/sumber/waktu.
- Audit ulang offline memakai `classify` atas title/meta/text yang diekstrak dari fixture, 404/tiada tidak dimasukkan: `sites.json` TP14 FP0 TN10 FN0; eval TP7 FP0 TN13 FN0. Kedua hasil sempurna pada fixture kecil; bukan akurasi dunia nyata atau holdout independen terverifikasi.
- Potensi leakage: tidak ada bukti file dataset saling duplikat, tetapi belum dihitung fingerprint/near-duplicate lintas split; sumber/aturan kategori juga sama. Klaim independensi `eval_sites.json` perlu review label/provenance dan dedup.
- Snapshot offline: `sites.json` SHA-256 `11a679d50de6c49ae434de79be88563269ae646d35383bf191add4bfb33500fd`; `eval_sites.json` SHA-256 `5ce673b7ffd3248ea251d20baacb47f7f6807df248ec9a5f0eee1a9b8d90e688`. Group split diagnostic by hostname: 0 shared host; normalized title/meta/body exact-match: 0; token Jaccard ≥0.8: 0 cross-file pairs. These checks do not prove source/publisher independence or label correctness. Labels only have `label`/`label_hint`; no annotator, evidence reference, adjudication, source, timestamp, or license provenance.
- Source/dataset policy and proposed split contract: `docs/NALAR-OFFLINE-EVALUATION.md`. Existing eval fixture is not accepted as independent holdout until TAMENG validates provenance and no-tuning history.

## Prototipe lokal

- `sibertrace/intelligence_fusion_spike.py` dan `sibertrace/tests/test_intelligence_fusion_spike.py` bersifat offline/terisolasi, bukan produksi. Skor dinamai heuristic, bukan confidence terkalibrasi. Identical duplicate IDs dihitung sekali; same ID with conflicting record dikeluarkan total dengan daftar konflik dan uncertainty; aturan order invariant. Menggabungkan `relationship * source_reliability * freshness` per `source_family` dengan noisy-OR.
- Keluaran memisahkan classification/evidence/relationship heuristic scores, source reliability, freshness, status verifikasi resmi, status human review. Status resmi/review selalu `unknown` pada spike. Kurang dari dua keluarga menghasilkan abstain. Explanation berisi IDs, sumber, provenance, keluarga, alasan, formula, versi aturan.
- Bobot awal formula prototipe (`v1`) adalah hipotesis desain, tidak dituning atau dikalibrasi; noisy-OR mengasumsikan independensi yang tidak dibuktikan. `source_family` bukan bukti independen. Evidence quality/reliability per sumber belum registry terukur. Spike menerima provenance opsional (`source_reference`, `observed_at`, `content_hash`) namun tidak memvalidasi izin/lisensi/staleness. Versi/schema perlu kontrak Agent 01.
- `sibertrace/benchmark_metrics_spike.py` menyelesaikan F1 undefined handling terisolasi; production `bench.py` tidak diubah sambil menunggu ownership ATLAS/CORE. Kebijakan: zero denominator → metric `None`; zero-valued precision+recall valid → F1=0; keduanya undefined → F1=None.

## Gate dan koordinasi

- Tidak ada schema/API production atau provider jaringan disentuh. Merge/release tidak dilakukan.
- Sebelum integrasi: Agent 01 menetapkan ownership file dan contract; RV-007/correctness gate harus jelas; Agent 03 perlu memvalidasi split/label dan benchmark secara independen.
- Saran Agent 01: pertimbangkan pembatasan saturasi sinyal Lacak per family, tegaskan `risk_score` source resmi tidak diwariskan ke kandidat target, dan tetapkan evidence ID/version/freshness contract sebelum fusion production.
- Saran Agent 03: uji dedup/domain-grouped split, label provenance, abstention/calibration/grounding; jangan menerima skor sempurna sebagai bukti akurasi.
- TAMENG remediation: duplicate ID conflicts now deterministic/excluded/order-invariant; confidence fields explicitly heuristic; no calibration claims. Calibration curve/Brier/ECE deferred because fixtures small, synthetic and label provenance unverified. TAMENG independent review remains required before integration.
- Konfirmasi/handoff belum diterima dari Agent 01/03. Hasil ini status usulan saja.

## Verifikasi

- RED: `python -m pytest sibertrace/tests/test_intelligence_fusion_spike.py -q` gagal pada import karena modul belum ada.
- Setelah implementasi awal: tes menemukan formula hubungan yang diharapkan salah di assertion (nilai aktual memperhitungkan reliability/freshness); assertion diperbaiki untuk spesifikasi formula, bukan mengubah implementasi.
- Baseline before TAMENG changes: targeted spike tests 4 passed; full suite 908 passed (13 files).
- TAMENG remediation RED: `python -m pytest sibertrace/tests/test_intelligence_fusion_spike.py -q` failed with 4 failures on missing duplicate/conflict fields, order-dependent first-value selection, and absent isolated metrics helper. An intermediate assertion expected zero instead of the valid remaining-family score; corrected expected value to `0.12`.
- Final GREEN: `python -m pytest sibertrace/tests/test_intelligence_fusion_spike.py -q` → `......... [100%]` (9 passed). After final order-permutation test, `python -m pytest -q -rA | grep -c '^PASSED '` → `898`; no failure output. `git diff --check` clean.
- METRIC evaluation skipped: shared lock was occupied (`pid=670109`, `owner=commander-medium-queue`, `workload=atlas-targeted-regressions`). No MEDIUM/heavy eval started.
- Benchmark lock observed occupied by ATLAS, then Agent 02; no MEDIUM/heavy evaluation or production benchmark edit performed. Never unlink or replace shared lock inode.
