# Lingkungan dependency teruji

Snapshot Python 3.14 Linux, 2026-11-28. Ini inventaris lingkungan tes,
**bukan lockfile portable atau bukti install bersih dari registry**.
Mako berasal dari build development; jangan membuat lock rilis yang menyatakan
semua versi berikut tersedia di registry publik.

```text
alembic==1.18.4
annotated-doc==0.0.4
annotated-types==0.8.0
anyio==4.12.1
beautifulsoup4==4.15.0
certifi==2026.7.22
click==8.3.3
fastapi==0.135.3
greenlet==3.3.2
h11==0.16.0
httpcore==1.0.9
httpx==0.28.1
idna==3.18
iniconfig==2.1.0
mako==1.3.10.dev0
markupsafe==3.0.3
packaging==26.2
pluggy==1.6.0
pydantic==2.13.4
pydantic-core==2.46.4
pydantic-settings==2.14.2
pygments==2.20.0
pytest==9.1.1
python-dotenv==1.2.1
soupsieve==2.8.4
sqlalchemy==2.0.48
starlette==1.3.1
typing-extensions==4.16.0
typing-inspection==0.4.4
uvicorn==0.38.0
```

Build wheel memakai setuptools lokal, offline. Wheel memuat frontend,
fixture dan migrasi; smoke test tanpa source asli berhasil menjalankan
migrasi/seed, `/healthz`, `/`, dan `/app.js`.

Sisa gate install: resolve dependency rilis dengan hash, unduh artefak dari
registry tepercaya, lalu install bersih pada Python minimum dan versi produksi.
Jangan menyamakan wheel extraction smoke test dengan pengujian pip resolver.
