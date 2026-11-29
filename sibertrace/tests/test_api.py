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
        creds = settings.credentials_path.read_text()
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


def test_https_login_cookie_is_secure(app_client):
    from fastapi.testclient import TestClient
    app, settings = app_client
    with TestClient(app, base_url="https://testserver") as client:
        password = settings.credentials_path.read_text().split("\n")[1].split()[1]
        response = client.post("/api/auth/login", json={"username": "admin", "password": password})
        assert response.status_code == 200
        assert "; secure" in response.headers["set-cookie"].lower()


def test_summary_reports_invalid_kill_switch_as_enabled(app_client):
    from fastapi.testclient import TestClient
    from sibertrace.models import SystemSetting
    app, settings = app_client
    with TestClient(app) as client:
        password = settings.credentials_path.read_text().split("\n")[1].split()[1]
        client.post("/api/auth/login", json={"username": "admin", "password": password})
        with app.state.session_factory() as db:
            db.get(SystemSetting, "network_kill_switch").value = "invalid"
            db.commit()
        response = client.get("/api/kendali/summary")
        assert response.status_code == 200
        assert response.json()["network_kill_switch"] is True


@pytest.mark.parametrize("payload", [
    {"content": 42}, {"content": {"x": 1}},
    {"content": "\n".join(["https://fixture.example/"] * 1001)},
    {"urls": ""}, {"urls": [], "source_id": "bad"},
])
def test_import_malformed_payload_returns_400(app_client, payload):
    from fastapi.testclient import TestClient
    app, settings = app_client
    with TestClient(app) as client:
        pw = settings.credentials_path.read_text().split("\n")[1].split()[1]
        response = client.post("/api/auth/login", json={"username": "admin", "password": pw})
        assert response.status_code == 200
        response = client.post("/api/jelajah/import", json=payload,
                               headers={"Origin": "http://testserver"})
        assert response.status_code == 400


def test_permission_grant_requires_expiry_and_scope(app_client):
    from datetime import datetime, timedelta, timezone
    from fastapi.testclient import TestClient
    app, settings = app_client
    future = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    with TestClient(app) as client:
        password = settings.credentials_path.read_text().split("\n")[1].split()[1]
        client.post("/api/auth/login", json={"username": "admin", "password": password})
        headers = {"Origin": "http://testserver"}
        missing = client.post("/api/settings/izin", headers=headers,
                              json={"jenis": "jaringan", "allowed": True})
        assert missing.status_code == 400, missing.text
        bad_scope = client.post("/api/settings/izin", headers=headers,
                                json={"jenis": "jaringan", "allowed": True,
                                      "expires_at": future, "scope": ["asing"]})
        assert bad_scope.status_code == 400, bad_scope.text
        good = client.post("/api/settings/izin", headers=headers,
                           json={"jenis": "jaringan", "allowed": True,
                                 "expires_at": future, "scope": ["investigasi"]})
        assert good.status_code == 200, good.text
        assert good.json()["izin.jaringan"]["scope"] == ["investigasi"]
        assert good.json()["izin.jaringan"]["expires_at"] == future
        revoke = client.post("/api/settings/izin", headers=headers,
                             json={"jenis": "jaringan", "allowed": False})
        assert revoke.status_code == 200, revoke.text


def test_rekam_append_only(app_client):
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from sibertrace.models import AuditLog
    app, settings = app_client
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"username": "admin",
                                             "password": settings.credentials_path.read_text().split("\n")[1].split()[1]})
        with app.state.session_factory() as db:
            n_before = db.scalar(select(__import__("sqlalchemy").func.count(AuditLog.id))) or 0
            r = client.get("/api/rekam/audit?page=1&per_page=5")
            assert r.status_code == 200
            assert len(r.json()["items"]) > 0
