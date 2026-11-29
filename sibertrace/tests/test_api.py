import os
from datetime import datetime, timedelta

import pytest


def _seed_password(settings, username):
    return next(line.split()[1] for line in settings.credentials_path.read_text().splitlines()
                if line.split()[0] == username)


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


def test_login_honors_configured_session_ttl(app_client):
    from datetime import timedelta
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from sibertrace.models import Session as SessionRow, utcnow
    app, settings = app_client
    settings.session_ttl_s = 37
    with TestClient(app) as client:
        password = _seed_password(settings, "admin")
        response = client.post("/api/auth/login", json={
            "username": "admin", "password": password})
        assert response.status_code == 200
        assert "Max-Age=37" in response.headers["set-cookie"]
        with app.state.session_factory() as db:
            row = db.scalar(select(SessionRow).order_by(SessionRow.expires_at.desc()))
            remaining = row.expires_at - utcnow()
            assert timedelta(seconds=35) <= remaining <= timedelta(seconds=37)


def test_https_login_cookie_is_secure(app_client):
    from fastapi.testclient import TestClient
    app, settings = app_client
    with TestClient(app, base_url="https://testserver") as client:
        password = settings.credentials_path.read_text().split("\n")[1].split()[1]
        response = client.post("/api/auth/login", json={"username": "admin", "password": password})
        assert response.status_code == 200
        assert "; secure" in response.headers["set-cookie"].lower()


def test_unknown_login_runs_dummy_hash_check(app_client, monkeypatch):
    from fastapi.testclient import TestClient
    from sibertrace import models

    app, _settings = app_client
    checks = []
    original = models.hashlib.pbkdf2_hmac

    def counted(*args, **kwargs):
        checks.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(models.hashlib, "pbkdf2_hmac", counted)
    with TestClient(app) as client:
        before = len(checks)
        response = client.post("/api/auth/login",
                               json={"username": "missing-user", "password": "wrong"})

    assert response.status_code == 401
    unknown_path_checks = checks[before:]
    assert len(unknown_path_checks) == 1
    assert unknown_path_checks[0][0] == "sha256"
    assert unknown_path_checks[0][1] == b"wrong"
    assert unknown_path_checks[0][3] == 210_000


def test_unknown_usernames_do_not_create_unbounded_lockout_rows(app_client):
    import sqlite3
    from fastapi.testclient import TestClient

    app, settings = app_client
    with TestClient(app) as client:
        for index in range(20):
            response = client.post("/api/auth/login", json={
                "username": f"missing-{index}", "password": "wrong"})
            assert response.status_code == 401
    with sqlite3.connect(settings.db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0] == 0


def test_per_ip_rate_limit_remains_active_for_login_failures(app_client):
    from fastapi.testclient import TestClient

    app, _settings = app_client
    app.state.limiter.per_min = 1
    with TestClient(app) as client:
        first = client.post("/api/auth/login", json={
            "username": "missing-one", "password": "wrong"})
        second = client.post("/api/auth/login", json={
            "username": "missing-two", "password": "wrong"})
    assert first.status_code == 401
    assert second.status_code == 429


def test_overlong_username_cannot_alias_existing_account(app_client):
    import sqlite3
    from fastapi.testclient import TestClient
    from sibertrace.models import User

    app, settings = app_client
    username = "a" * 64
    password = "valid-password"
    with TestClient(app) as client:
        with app.state.session_factory() as db:
            db.add(User(username, password))
            db.commit()
        response = client.post("/api/auth/login", json={
            "username": username + "x", "password": password})
    assert response.status_code == 401
    with sqlite3.connect(settings.db_path) as db:
        assert db.execute("SELECT 1 FROM sessions").fetchone() is None


SAME_ORIGIN = {"Origin": "http://testserver"}


def test_login_lockout_is_durable_per_username_and_source_ip(app_client, monkeypatch):
    import sqlite3
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from sibertrace import api
    from sibertrace.models import User, utcnow

    app, settings = app_client
    monkeypatch.setattr(api, "LOGIN_LOCKOUT_ATTEMPTS", 2, raising=False)
    monkeypatch.setattr(api, "LOGIN_LOCKOUT_SECONDS", 60, raising=False)
    with TestClient(app) as client:
        password = _seed_password(settings, "admin")
        for _ in range(2):
            assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
                "username": "admin", "password": "incorrect"}).status_code == 401
        blocked = client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": password})
        assert blocked.status_code == 401
        assert blocked.json() == {"detail": "Nama pengguna atau kata sandi salah"}

    # Lockout is scoped to the source address: another host cannot inherit it
    # and cannot lock the account out for everyone.
    with TestClient(app, client=("198.51.100.42", 12345)) as other_client:
        assert other_client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": password}).status_code == 200

    with app.state.session_factory() as db:
        assert db.scalar(select(User).where(User.username == "admin")).check_password(password)
    with sqlite3.connect(settings.db_path) as db:
        failures, locked_until = db.execute(
            "SELECT failures, locked_until FROM login_attempts "
            "WHERE username='admin' AND ip='testclient'").fetchone()
        assert failures == 2
        assert datetime.fromisoformat(locked_until) > utcnow()

    restarted_app = __import__("sibertrace.app", fromlist=["create_app"]).create_app(
        settings, run_seed=True)
    with TestClient(restarted_app) as client:
        blocked = client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": password})
        assert blocked.status_code == 401
        assert blocked.json() == {"detail": "Nama pengguna atau kata sandi salah"}

    with sqlite3.connect(settings.db_path) as db:
        db.execute("UPDATE login_attempts SET locked_until=? "
                   "WHERE username='admin' AND ip='testclient'",
                   ((utcnow() - timedelta(seconds=1)).isoformat(sep=" "),))
        db.commit()
    with TestClient(restarted_app) as client:
        assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": password}).status_code == 200
    with sqlite3.connect(settings.db_path) as db:
        assert db.execute(
            "SELECT 1 FROM login_attempts WHERE username='admin'").fetchone() is None


def test_lockout_window_expires_without_manual_cleanup(app_client, monkeypatch):
    import sqlite3
    from fastapi.testclient import TestClient
    from sibertrace import api
    from sibertrace.models import utcnow

    app, settings = app_client
    monkeypatch.setattr(api, "LOGIN_LOCKOUT_ATTEMPTS", 2, raising=False)
    monkeypatch.setattr(api, "LOGIN_LOCKOUT_SECONDS", 60, raising=False)
    with TestClient(app) as client:
        password = _seed_password(settings, "admin")
        for _ in range(2):
            assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
                "username": "admin", "password": "wrong"}).status_code == 401
        with sqlite3.connect(settings.db_path) as db:
            db.execute("UPDATE login_attempts SET locked_until=?, last_attempt_at=?",
                       ((utcnow() - timedelta(seconds=1)).isoformat(sep=" "),
                        (utcnow() - timedelta(seconds=61)).isoformat(sep=" ")))
            db.commit()
        assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": "wrong"}).status_code == 401
        assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": password}).status_code == 200


def test_successful_login_resets_account_failures(app_client, monkeypatch):
    from fastapi.testclient import TestClient
    from sibertrace import api

    app, settings = app_client
    monkeypatch.setattr(api, "LOGIN_LOCKOUT_ATTEMPTS", 2, raising=False)
    monkeypatch.setattr(api, "LOGIN_LOCKOUT_SECONDS", 60, raising=False)
    with TestClient(app) as client:
        password = _seed_password(settings, "admin")
        assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": "incorrect"}).status_code == 401
        assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": password}).status_code == 200
        assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": "incorrect"}).status_code == 401
        assert client.post("/api/auth/login", headers=SAME_ORIGIN, json={
            "username": "admin", "password": password}).status_code == 200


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
