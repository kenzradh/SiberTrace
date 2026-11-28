# Audit Implementasi SiberTrace (2026-11-28)

## Struktur

```
/
├── sibertrace/
│   ├── app.py            # FastAPI app + lifespan (alembic + seed + worker)
│   ├── api.py            # 13 modul, router /api/*
│   ├── bench.py          # benchmark dataset sintetis
│   ├── config.py         # Settings (env, pydantic-settings)
│   ├── db.py             # engine SQLite, FK on, WAL
│   ├── models.py         # ORM + state machine
│   ├── urls.py           # validasi URL + dedupe kunci
│   ├── ssrf.py           # guard fetch (IP publik, redirect, ukuran)
│   ├── security.py       # sesi, RBAC, rate limit, header
│   ├── rekam.py          # audit log append-only (trigger)
│   ├── nalar.py          # klasifikasi hibrida
│   ├── ai.py             # adapter provider (echo/ollama/deepseek/netra)
│   ├── sources.py        # adapter sumber (manual/file/fixture) + impor
│   ├── pipeline.py       # jobs, checkpoint, retry, cancel, pemulihan
│   ├── sidik.py          # state machine + klaim
│   ├── seed.py           # inisialisasi DB
│   ├── deps.py           # get_db/get_user
│   ├── alembic/          # migrasi
│   ├── data/fixtures/    # dataset sintetis (23 situs)
│   └── tests/            # 26 tes (unit/integrasi/API)
├── frontend/             # SPA static (vanilla JS)
├── pyproject.toml
├── README.md  .env.example  .gitignore  CHANGELOG.md
├── docs/                 # 7 + 3 dokumen rancangan
└── pyproject.toml
```

## Modul

| Modul | File | Status | Tes |
|---|---|---|---|
| Kendali | api.py:`/kendali/summary` | OK | test_api |
| Jelajah | api.py:`/jelajah/*`, sources.py | OK | test_pipeline, manual |
| Saring | urls.py, pipeline.py (kemiripan) | OK | test_urls |
| Sisir | pipeline.py:`run_sisir`, ssrf.py | OK | test_pipeline |
| Jejak | pipeline.py:`run_jejak` | OK | test_pipeline |
| Nalar | nalar.py | OK | test_benchmark (precision/recall) |
| Mata | — (deferred) | — | — |
| Jaring | — (deferred) | — | — |
| Sidik | sidik.py | OK | test_sidik |
| Bukti | pipeline.py:`run_bukti` | OK | test_pipeline |
| Lapor | api.py:`/lapor/*` | OK | test_api |
| Tameng | security.py, app.py middleware | OK | test_api, login, rate limit |
| Rekam | rekam.py, api.py:`/rekam/*` | OK | test_api |

## Database

- 19 tabel SQLAlchemy, Alembic migrasi `9102b9a97943`.
- FK on, WAL, trigger append-only, checkpoint per job dalam 1 transaksi.
- Tidak ada drift antara model dan migrasi (drift-check kosong).

## Endpoint API (/api)

| Modul | Metode & Path |
|---|---|
| Auth | POST /auth/login, /auth/logout, GET /auth/me |
| Kendali | GET /healthz, /kendali/summary |
| Jelajah | GET /jelajah/sources, POST /jelajah/sources, POST /jelajah/sources/{id}/enable, POST /jelajah/import, GET /jelajah/candidates, POST /jelajah/candidates/{id}/pipeline, GET /jelajah/jobs |
| Sidik | GET /sidik/queue, POST /sidik/{id}/claim, /release, /transisi |
| Bukti | GET /bukti, POST /bukti/{id}/verify |
| Lapor | GET+POST /lapor/reports, GET /lapor/reports/{id}, GET /lapor/reports/{id}/export, POST /lapor/reports/{id}/status |
| Rekam | GET /rekam/audit, GET /rekam/security-events |
| Nalar | GET /nalar/providers, POST /nalar/providers/{slug}/enable |
| Settings | GET/POST /settings |
| Pipeline | POST /pipeline/process |

## Dependensi

Backend: fastapi, uvicorn, sqlalchemy, alembic, pydantic, pydantic-settings, httpx, beautifulsoup4, pytest. Frontend: vanilla (tanpa dependency eksternal).

## Pengujian

26 tes (lihat HASIL-PENGUJIAN.md). Benchmark deterministik 0.78s, 108MB RSS peak.

## Git status

Bukan repositori git (workspace bukan git repo). Tidak ada commit.

## Hambatan

- Mata (OCR) dan Jaring (relasi domain) belum diimplementasi — backlog roadmap.
- Ollama/DeepSeek/Netra: belum diverifikasi di lingkungan nyata (default `none`).
- Frontend vanilla SEBAGAI pengganti Next.js (strategi yang disepakati: static SPA dimulai 30 Nov).
- Satu false positive diketahui: `sekolahkeuangan.example` (kategori pinjol_ilegal yang bukan pinjol — sekolah edukasi).
