# SiberTrace 1.0.0rc1 — offline release candidate

Status: local candidate, offline-only. No provider activation, push, merge, or public release.

## Source and official-data policy

- Use public/official source data only with documented authorization and source terms.
- Import operator-provided official records; retain source URL, retrieval time, file SHA-256, provenance, and operator identity.
- Keep all external collectors disabled in simulation. Synthetic fixtures must never be represented as official evidence.
- See `docs/security/RV-007.md` for unresolved total-provider-deadline limitation and fail-closed gate.

## Build and local verification

From clean checkout of final candidate commit:

```sh
python -m pytest -o addopts='' -q --tb=short
node sibertrace/tests/browser_smoke.mjs
alembic -c sibertrace/alembic.ini upgrade head
python -m build --outdir dist
python -m pip install --no-deps --target /tmp/sibertrace-rc1-wheel dist/*.whl
sha256sum dist/*
```

Browser smoke harness requires Chromium/Playwright or installed browser; run packaged command documented in `sibertrace/tests/run_browser_smoke.py` when required environment vars are set. Migration acceptance must cover empty DB and upgrade from prior supported head. Synthetic simulation must use isolated temporary data directory and must produce zero external network requests.

Do not label build immutable until evidence records commit hash, clean working tree, test exit codes, migration head, browser result, simulation network proof, wheel metadata/install result, archive contents, and checksums. No artifact from an earlier source tree substitutes for final-source evidence.
