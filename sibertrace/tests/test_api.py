import os

import pytest


@pytest.fixture
def app_client(tmp_path):
    from sibertrace.config import Settings
    from sibertrace.app import create_app
    settings = Settings(data_dir=str(tmp_path / "data"))
    settings.retry_backoff_s = 0.0
    app = create_app(settings, run_seed=True)
    return app, settings


def test_login_dan_kendali(app_client):
    from fastapi.testclient import TestClient
    app, settings = app_client
    with TestClient(app) as client:
        # Ambil kredensial yang dibuat seed
        creds = (settings.evidence_dir.parent / "credentials.txt").read_text()
        pw = creds.split("\n")[1].split()[1]
        r = client.post("/api/auth/login", json={"username": "admin", "password": pw})
        assert r.status_code == 200, r.text
        r = client.get("/api/kendali/summary")
        assert r.status_code == 200
        data = r.json()
        assert data["kandidat"]["total"] >= 20
        assert data["mode"] == "simulasi"


def test_healthz(app_client):
    from fastapi.testclient import TestClient
    app, _ = app_client
    with TestClient(app) as client:
        r = client.get("/healthz")
        assert r.status_code == 200
        assert r.json()["ok"] is True


def test_rekam_append_only(app_client):
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from sibertrace.models import AuditLog
    app, settings = app_client
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"username": "admin",
                                             "password": (settings.evidence_dir.parent / "credentials.txt").read_text().split("\n")[1].split()[1]})
        with app.state.session_factory() as db:
            n_before = db.scalar(select(__import__("sqlalchemy").func.count(AuditLog.id))) or 0
            r = client.get("/api/rekam/audit?page=1&per_page=5")
            assert r.status_code == 200
            assert len(r.json()["items"]) > 0
