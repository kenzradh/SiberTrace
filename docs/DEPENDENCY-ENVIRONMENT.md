# Lingkungan dependency teruji

Lock rilis: `requirements.lock` (universal, dengan hash SHA256), dihasilkan
dari `pyproject.toml` + extra `dev` memakai uv 0.13.8:

```bash
uv pip compile pyproject.toml --extra dev --universal --generate-hashes \
  -o requirements.lock
```

Install bersih yang diuji pada Python 3.14 Linux:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/pip install --no-deps -e .
.venv/bin/python -m pytest -q
```

Hasil 2026-11-29: install lock + editable tanpa dependency resolution ulang
berhasil, suite **659 passed in 45.39s** pada commit lock (`4b0e962`).
Suite aktual snapshot gabungan Phase 2: **909 passed in 57.88s** (Python 3.14
lokal). Versi terpilih pada Python 3.14: fastapi 0.165.0,
starlette 1.10.0, sqlalchemy 2.1.9, pydantic 2.14.4, cryptography 50.0.2,
pytest 9.2.0. Lock universal menyertakan marker Python/platform; CI 3.11/3.13
memakai file yang sama dan hijau pada run `46177682405`.

CI (`.github/workflows/ci.yml`) memasang `requirements.lock` lalu
`pip install --no-deps -e .` sebelum suite; matriks 3.11/3.13 menjadi bukti
resolusi lock pada dua versi minimum/produksi. Wheel tetap dibangun dengan
`pip wheel . --no-deps`.

Sisa gate:

- Lock harus di-regenerasi manual saat dependency berubah; belum ada job
  pemeriksa freshness (CI akan gagal bila dependency baru tidak masuk lock
  karena `--no-deps`, tetapi tidak memeriksa versi).
- `uv` hanya alat pengembangan lokal, bukan dependency runtime/CI.
- Install wheel dari registry dan upgrade drift database belum diuji ulang
  pada putaran ini.
