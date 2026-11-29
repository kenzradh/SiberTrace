# Keputusan

- **2026-11-29 PRIME continuation authorization:** Project Owner approved all remaining local roadmap work (Rust, Go/NADI, full benchmark, optimizations, adaptive resource governor, RV-007 ST-009–018, migration integrity, concurrency/recovery, intelligence, frontend, security, architecture, dependencies, docs, regression, packaging, trusted artifact promotion, local release candidate). PRIME is sole engineering owner. Do not re-request this authorization. Keep execution local; no push, main merge, public release, real/external provider, paid API, or live-target scanning without separate approval. Preserve sandboxing, shared resource lock, measured results only, exact-SHA evidence, Python fallback, and review separation: self-review is not independent audit.
- Browser process budget: do not apply Python's 2 GiB `RLIMIT_AS` to Chromium; measured result is exit `-5`. Browser run with `--nproc=96` produced `EAGAIN` at Node launch during the 967-test suite overlap. Retain process limits, raise only after current-process census and resource measurement; browser and test runs remain serialized under shared lock.

- Model ditemukan melalui katalog: `9router/kenari/qwen3-8-27b-uncensored`.
- CLI terpasang: OpenCode v2.3.0. Agent 02 dijalankan sebagai proses CLI kedua, bukan simulasi.
- Sesi aktual SP-001: `ses_dde8f5e4dffe9mztVC5qEzqn8D`; proses induk `147410`, batas 600 detik. Log proses disimpan di `/tmp/opencode/`, tidak dipublikasikan.
- Branch utama pengembangan `agent/primary`; spesialis `agent/specialist` pada worktree terpisah.
- Putaran SP-001 read-only terhadap kode; hanya menulis `.agent/specialist/` dan handoff miliknya. Tidak menjalankan kode repo atau merge/push.
- Agent 01 memiliki `sibertrace/backup.py`, tes backup, koordinasi, dokumentasi. Agent 02 tidak mengedit file itu.
- Maksimal dua delegasi pada putaran ini, timeout 600 detik per proses; tanpa retry otomatis. Tarif model tidak dipublikasikan katalog: biaya USD tidak dapat dijamin; konteks dibatasi ke file relevan.
- Tidak ada rahasia, kredensial atau bukti sensitif dalam komunikasi; tidak mengaktifkan jaringan investigasi, crawling, submit atau provider AI aplikasi.
- SP-001 berhenti pada timeout 600 detik (exit 124). Hasil parsial `.agent/specialist/FINDINGS.md` ada di worktree spesialis, belum diintegrasikan atau dianggap terverifikasi. Tidak retry otomatis.
- PERF-001 memakai `legacy` sebagai pembanding historis; `seed_batch`, `dedupe`, dan `correlation` berjalan sebagai child process terpisah. Fase compute memakai SQLite backup dari seed agar dataset identik.
- PERF-001 memakai bounded ORM seed (`BATCH=1_000`), signature dataset, query count, RSS/PSS, Python allocations, CPU/wall time, `/proc/<pid>/io`, dan output equivalence. `native_alloc_bytes` tetap `null` tanpa allocator instrumentation.
- PERF-001 parent benchmark memegang non-blocking `flock` di `/tmp/opencode/sibertrace-benchmark.lock`; benchmark menolak overlap. Benchmark 1.000+ ditahan saat suite Agent 01 aktif.
- PERF-001 remediation: legacy record insert restored to one `db.add_all(records)` after ID assignment; unavailable RSS/PSS/disk I/O report `null`; sampling interval configurable; full-output digest and persist query buckets covered by lightweight tests. No heavy run performed.
