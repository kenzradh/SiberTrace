"""Pusat penyedia AI: rahasia, egress, discovery mock, katalog, RBAC."""
import json

import pytest
from fastapi.testclient import TestClient

ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture(scope="module")
def app_env(tmp_path_factory):
    from sibertrace import pipeline
    from sibertrace.app import create_app
    from sibertrace.config import Settings

    settings = Settings(
        _env_file=None,
        data_dir=str(tmp_path_factory.mktemp("ai-provider-center")),
        profile="simulasi", rate_limit_per_min=100_000,
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pipeline, "worker_loop", lambda app: None)
        app = create_app(settings, run_seed=True)
        with TestClient(app) as client:
            yield app, client, settings
        app.state.session_factory.kw["bind"].dispose()


def _password(settings, username="admin"):
    for line in settings.credentials_path.read_text().splitlines()[1:]:
        parts = line.split()
        if len(parts) == 2 and parts[0] == username:
            return parts[1]
    raise AssertionError(f"kredensial {username} tidak ditemukan")


def login(client, settings, username="admin"):
    response = client.post("/api/auth/login", headers=ORIGIN, json={
        "username": username, "password": _password(settings, username)})
    assert response.status_code == 200, response.text


def create_provider(client, **overrides):
    body = {
        "nama": "Gateway Uji", "koneksi": "openai",
        "endpoint": "https://gateway.example/v1", "api_key": "sk-secret-alpha",
        "auth_mode": "bearer", "enabled": True,
    }
    body.update(overrides)
    response = client.post("/api/nalar/providers", json=body, headers=ORIGIN)
    assert response.status_code == 200, response.text
    return response.json()


def test_secret_store_roundtrip_uses_separate_key_file(tmp_path):
    from sibertrace.ai_secrets import SecretStore

    store = SecretStore(tmp_path)
    token = store.encrypt("sk-secret-alpha")
    assert token and "sk-secret-alpha" not in token
    assert store.decrypt(token) == "sk-secret-alpha"
    assert (tmp_path / "secret.key").stat().st_mode & 0o777 == 0o600
    assert store.fingerprint("sk-secret-alpha") != store.fingerprint("sk-secret-beta")
    assert "sk-secret" not in store.fingerprint("sk-secret-alpha")


@pytest.mark.parametrize("base,allow,ok", [
    ("https://gateway.example/v1", False, True),
    ("http://gateway.example/v1", False, False),
    ("http://127.0.0.1:11434/v1", True, True),
    ("http://127.0.0.1:11434/v1", False, False),
    ("http://localhost:11434", True, True),
    ("https://user:pass@gateway.example/v1", False, False),
    ("https://gateway.example/v1?x=1", False, False),
])
def test_base_url_policy(base, allow, ok):
    from sibertrace.ai_providers import ProviderConfigError, validate_base_url

    if ok:
        assert validate_base_url(base, allow_loopback=allow) == base.rstrip("/")
    else:
        with pytest.raises(ProviderConfigError):
            validate_base_url(base, allow_loopback=allow)


def test_catalog_url_never_doubles_v1():
    from sibertrace.ai_providers import ProviderConfigError, catalog_url

    assert catalog_url("https://gateway.example/v1") == "https://gateway.example/v1/models"
    assert catalog_url("https://gateway.example/v1/") == "https://gateway.example/v1/models"
    with pytest.raises(ProviderConfigError):
        catalog_url("https://gateway.example/v1/models")


def test_create_provider_redacts_and_encrypts_key(app_env):
    from sibertrace.models import AIProvider, AuditLog

    app, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Gateway Rahasia", slug="gateway-rahasia",
                           api_key="sk-secret-alpha")
    assert data["has_key"] is True
    assert data["key_fingerprint"].startswith("sha256:")
    assert data["key_fingerprint"] != "sk-secret-alpha"
    assert "api_key" not in data
    assert "sk-secret-alpha" not in json.dumps(data)

    with app.state.session_factory() as db:
        row = db.get(AIProvider, data["id"])
        assert row.api_key_enc and "sk-secret-alpha" not in row.api_key_enc
        details = [a.detail for a in db.query(AuditLog).filter_by(
            aksi="provider_dibuat").all()]
    assert details and all("sk-secret-alpha" not in (d or "") for d in details)
    listed = client.get("/api/nalar/providers")
    assert listed.status_code == 200
    assert "sk-secret-alpha" not in listed.text


@pytest.mark.parametrize("payload,status", [
    ({"nama": "Remote HTTP", "endpoint": "http://gateway.example/v1"}, 400),
    ({"nama": "Tanpa Key", "api_key": "", "auth_mode": "bearer"}, 400),
    ({"nama": "Skema Salah", "endpoint": "ftp://gateway.example/v1"}, 400),
])
def test_create_provider_validation(app_env, payload, status):
    _, client, settings = app_env
    login(client, settings)
    body = {"koneksi": "openai", "api_key": "sk-secret-alpha",
            "auth_mode": "bearer", "endpoint": "https://gateway.example/v1"}
    body.update(payload)
    response = client.post("/api/nalar/providers", json=body, headers=ORIGIN)
    assert response.status_code == status, response.text


def test_duplicate_slug_conflict(app_env):
    _, client, settings = app_env
    login(client, settings)
    create_provider(client, nama="Duplikat", slug="duplikat")
    response = client.post("/api/nalar/providers", json={
        "nama": "Duplikat 2", "slug": "duplikat", "koneksi": "openai",
        "endpoint": "https://gateway.example/v1", "api_key": "sk-secret-beta",
        "auth_mode": "bearer"}, headers=ORIGIN)
    assert response.status_code == 409


def test_rbac_and_csrf(app_env):
    _, client, settings = app_env
    login(client, settings, "analis_a")
    assert client.get("/api/nalar/providers").status_code == 200
    denied = client.post("/api/nalar/providers", json={
        "nama": "Analis", "koneksi": "offline"}, headers=ORIGIN)
    assert denied.status_code == 403

    login(client, settings, "operator")
    assert client.get("/api/nalar/providers").status_code == 403

    login(client, settings)
    no_origin = client.post("/api/nalar/providers", json={
        "nama": "Tanpa Origin", "koneksi": "offline"})
    assert no_origin.status_code == 403


def test_discovery_mock_idempotent_and_zero_network(app_env, monkeypatch):
    from sibertrace import ai_providers

    app, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Discovery Mock", slug="discovery-mock")

    def forbidden(*args, **kwargs):
        raise AssertionError("discovery mengirim HTTP di mode simulasi")

    monkeypatch.setattr(ai_providers, "_request_json", forbidden)
    first = client.post(f"/api/nalar/providers/{data['id']}/discover", headers=ORIGIN)
    assert first.status_code == 200, first.text
    assert first.json()["mode"] == "mock"
    assert first.json()["ditambah"] == 3
    second = client.post(f"/api/nalar/providers/{data['id']}/discover", headers=ORIGIN)
    assert second.status_code == 200
    assert second.json()["ditambah"] == 0
    assert second.json()["diperbarui"] == 3

    models = client.get(f"/api/nalar/providers/{data['id']}/models")
    assert models.status_code == 200
    assert models.json()["total"] == 3
    ids = {m["model_id"] for m in models.json()["items"]}
    assert ids == {"simulasi-ringan", "simulasi-seimbang", "simulasi-vision"}
    filtered = client.get(f"/api/nalar/providers/{data['id']}/models",
                          params={"q": "vision"})
    assert filtered.json()["total"] == 1


def test_task_routing_playground_and_compare_offline(app_env):
    app, client, settings = app_env
    login(client, settings)
    made = []
    for slug in ("rute-satu", "rute-dua"):
        data = create_provider(client, nama=slug, slug=slug, koneksi="offline",
                               endpoint="", api_key="", auth_mode="none", enabled=True)
        model = client.post(f"/api/nalar/providers/{data['id']}/models", json={
            "model_id": "model-" + slug, "capabilities": {"structured_output": True}},
            headers=ORIGIN)
        assert model.status_code == 200, model.text
        made.append((data, "model-" + slug))
    saved = client.post("/api/nalar/routes", json={
        "task": "klasifikasi", "provider_slug": "rute-satu", "model_id": "model-rute-satu",
        "fallback_provider_slug": "rute-dua", "fallback_model_id": "model-rute-dua",
    }, headers=ORIGIN)
    assert saved.status_code == 200, saved.text
    assert saved.json()["fallback_provider_slug"] == "rute-dua"
    routes = client.get("/api/nalar/routes")
    assert routes.status_code == 200
    task = next(t for t in routes.json()["tasks"] if t["task"] == "klasifikasi")
    assert [t["role"] for t in task["targets"]] == ["primary", "fallback"]
    assert all(t["enabled"] for t in task["targets"])

    body = {"title": "Slot", "text": "slot gacor deposit withdraw", "provider_slug": "rute-satu",
            "model_id": "model-rute-satu"}
    play = client.post("/api/nalar/playground", json=body, headers=ORIGIN)
    assert play.status_code == 200, play.text
    assert play.json()["sintetis"] is True
    assert play.json()["hasil"]["status"] == "sukses"
    assert play.json()["provider"] == "rute-satu"

    compared = client.post("/api/nalar/bandingkan", json={
        "title": "Slot", "text": "slot gacor deposit withdraw",
        "targets": [{"provider_slug": "rute-satu", "model_id": "model-rute-satu"},
                    {"provider_slug": "rute-dua", "model_id": "model-rute-dua"}]},
        headers=ORIGIN)
    assert compared.status_code == 200, compared.text
    assert len(compared.json()["hasil"]) == 2
    assert all(r["status"] == "sukses" for r in compared.json()["hasil"])

    remote = create_provider(client, nama="Remote Playground", slug="remote-playground")
    blocked = client.post("/api/nalar/playground", json={
        "title": "x", "text": "x", "provider_slug": remote["slug"]}, headers=ORIGIN)
    assert blocked.status_code == 400
    assert "diblokir" in blocked.json()["detail"]

    bad = client.post("/api/nalar/routes", json={
        "task": "klasifikasi", "provider_slug": "rute-satu", "model_id": "tidak-ada"},
        headers=ORIGIN)
    assert bad.status_code == 400

    usage = client.get("/api/nalar/pemakaian")
    assert usage.status_code == 200
    assert usage.json()["biaya"]["mata_uang"] == "USD"


def test_connection_test_mock_never_uses_network(app_env, monkeypatch):
    from sibertrace import ai_providers

    _, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Uji Mock", slug="uji-mock")

    def forbidden(*args, **kwargs):
        raise AssertionError("uji koneksi mengirim HTTP di mode simulasi")

    monkeypatch.setattr(ai_providers, "_request_json", forbidden)
    assert client.post("/api/nalar/egress-test", json={"allow": True},
                       headers=ORIGIN).status_code == 200
    response = client.post(f"/api/nalar/providers/{data['id']}/test", headers=ORIGIN)
    assert response.status_code == 200
    assert response.json()["mode"] == "mock"
    # Gate tetap tertutup lagi agar proses berikutnya tidak mewarisi izin uji.
    client.post("/api/nalar/egress-test", json={"allow": False}, headers=ORIGIN)


def test_manual_model_default_switch_and_egress_gate(app_env):
    from sibertrace.ai import provider_from_row
    from sibertrace.models import AIProvider, SystemSetting

    app, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Default Uji", slug="default-uji",
                           endpoint="http://127.0.0.1:11434",
                           koneksi="lokal", auth_mode="none", api_key="")
    manual = client.post(f"/api/nalar/providers/{data['id']}/models", json={
        "model_id": "model-manual", "display_name": "Model Manual",
        "capabilities": {"structured_output": True}}, headers=ORIGIN)
    assert manual.status_code == 200, manual.text
    assert manual.json()["source"] == "manual"
    assert manual.json()["capabilities"] == {"structured_output": True}

    chosen = client.post(f"/api/nalar/providers/{data['id']}/default",
                         json={"model_id": "model-manual"}, headers=ORIGIN)
    assert chosen.status_code == 200, chosen.text
    with app.state.session_factory() as db:
        assert db.get(SystemSetting, "ai.provider").value == "default-uji"
        assert db.get(SystemSetting, "ai.model").value == "model-manual"
        assert db.get(SystemSetting, "ai.egress_test").value == "false"
        row = db.get(AIProvider, data["id"])
        assert row.enabled is True
        adapter = provider_from_row(row, "model-manual", settings)
        assert adapter is not None and adapter.model == "model-manual"

    missing = client.post(f"/api/nalar/providers/{data['id']}/default",
                          json={"model_id": "tidak-ada"}, headers=ORIGIN)
    assert missing.status_code == 404


def test_disabled_provider_is_reported_and_not_available(app_env):
    _, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Nonaktif", slug="nonaktif")
    response = client.post(f"/api/nalar/providers/{data['id']}",
                           json={"enabled": False}, headers=ORIGIN)
    assert response.status_code == 200
    assert response.json()["enabled"] is False
    listed = client.get("/api/nalar/providers").json()["providers"]
    row = next(p for p in listed if p["id"] == data["id"])
    assert row["enabled"] is False


@pytest.mark.parametrize("status,message", [
    (401, "autentikasi provider ditolak (401)"),
    (403, "akses provider ditolak (403)"),
    (404, "endpoint katalog tidak ditemukan (404)"),
    (429, "provider membatasi permintaan (429)"),
    (0, "koneksi provider gagal: ReadTimeout"),
])
def test_discovery_errors_are_mapped_without_raw_body(app_env, monkeypatch,
                                                      status, message):
    from sibertrace import ai_providers

    _, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama=f"Error {status}", slug=f"error-{status}")

    def fail(*args, **kwargs):
        raise ai_providers.ProviderFetchError(status, message)

    monkeypatch.setattr(ai_providers, "discover", fail)
    response = client.post(f"/api/nalar/providers/{data['id']}/discover",
                           headers=ORIGIN)
    assert response.status_code == 502
    assert response.json()["detail"] == message


def test_provider_connection_maps_transport_error(app_env, monkeypatch):
    from sibertrace import ai_providers

    app, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Transport Error",
                           slug="transport-error")

    monkeypatch.setattr(ai_providers, "network_allowed",
                        lambda *args, **kwargs: True)
    monkeypatch.setattr(ai_providers, "egress_target",
                        lambda *args, **kwargs: ai_providers.EgressTarget(
                            "https://gateway.example/v1", "gateway.example", 443,
                            ("93.184.216.34",)))

    def timeout(*args, **kwargs):
        raise TimeoutError("jaringan lambat")

    monkeypatch.setattr(ai_providers, "_request_json", timeout)
    response = client.post(f"/api/nalar/providers/{data['id']}/test",
                           headers=ORIGIN)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "timeout"
    assert "sk-secret" not in response.text


def test_ai_provider_egress_rejects_dns_rebinding_between_guard_and_connect(monkeypatch):
    from sibertrace import ai_providers
    resolutions = []

    def resolve(host, port, *args, **kwargs):
        resolutions.append(host)
        ip = "93.184.216.34" if len(resolutions) == 1 else "127.0.0.1"
        return [(2, 1, 6, "", (ip, 0))]

    monkeypatch.setattr(ai_providers.socket, "getaddrinfo", resolve)
    target = ai_providers.egress_target("https://rebind.example/v1",
                                        allow_loopback=False)
    assert target.ips == ("93.184.216.34",)
    assert resolutions == ["rebind.example"]


def test_unreadable_key_degrades_without_crash(app_env, monkeypatch):
    from sibertrace import ai_providers
    from sibertrace.ai_secrets import SecretStoreError

    _, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Kunci Hilang", slug="kunci-hilang")
    monkeypatch.setattr(ai_providers.SecretStore, "decrypt",
                        lambda self, token: (_ for _ in ()).throw(
                            SecretStoreError("API key tidak dapat didekripsi; ganti key")))
    tested = client.post(f"/api/nalar/providers/{data['id']}/test", headers=ORIGIN)
    assert tested.status_code == 200, tested.text
    assert tested.json()["status"] == "kunci_tidak_terbaca"
    assert "pasang ulang key" in tested.json()["pesan"]


def test_discover_unreadable_key_maps_to_safe_error(monkeypatch):
    from sibertrace import ai_providers
    from sibertrace.ai_secrets import SecretStoreError

    monkeypatch.setattr(ai_providers, "network_allowed", lambda *args: True)
    monkeypatch.setattr(ai_providers, "provider_key",
                        lambda *args: (_ for _ in ()).throw(
                            SecretStoreError("API key tidak dapat didekripsi")))
    with pytest.raises(ai_providers.ProviderFetchError) as caught:
        ai_providers.discover(None, None, object())
    assert "tersimpan tidak dapat didekripsi" in str(caught.value)
    assert "ganti key" not in str(caught.value)


def test_empty_catalog_returns_404(app_env, monkeypatch):
    from sibertrace import ai_providers

    _, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Kosong", slug="katalog-kosong")
    monkeypatch.setattr(ai_providers, "discover", lambda *a, **k: ([], "mock"))
    response = client.post(f"/api/nalar/providers/{data['id']}/discover",
                           headers=ORIGIN)
    assert response.status_code == 404


def test_parse_catalog_rejects_broken_payload():
    from sibertrace.ai_providers import ProviderFetchError, parse_catalog

    with pytest.raises(ProviderFetchError):
        parse_catalog({"data": "bukan-list"})
    parsed = parse_catalog({"data": [{"id": "m1", "context_length": 8192},
                                     {"id": "m1"}, {"id": ""}, "m2"]})
    assert [m.model_id for m in parsed] == ["m1", "m2"]
    assert parsed[0].context_window == 8192


def test_provider_dns_dipin_ke_ip_tervalidasi(monkeypatch):
    import http.client
    import socket
    from sibertrace import ai_providers

    resolves = []
    connected = []

    class Response:
        status = 200
        def read(self, size=-1):
            return b'{"data": []}'
    class Connection:
        def __init__(self, *args, **kwargs):
            self._context = kwargs["context"]
            self.timeout = kwargs["timeout"]
        def request(self, method, path, headers):
            sock = socket.create_connection((target.ips[0], target.port), self.timeout)
            self._context.wrap_socket(sock, server_hostname=target.host)
            connected.append((method, path, headers))
        def getresponse(self): return Response()
        def close(self): pass
    class TLS:
        def create_default_context(self): return self
        def wrap_socket(self, sock, *, server_hostname):
            connected.append((sock, server_hostname))
            return sock

    def resolve(host, port, *args, **kwargs):
        resolves.append(host)
        ip = "93.184.216.34" if len(resolves) == 1 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "create_connection", lambda address, timeout:
                        (connected.append((address, timeout)) or object()))
    monkeypatch.setattr(ai_providers, "ssl", TLS(), raising=False)
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    target = ai_providers.egress_target("https://provider.example/v1",
                                        allow_loopback=False)
    result = ai_providers._request_json("https://provider.example/v1/models?q=1",
                                        headers={}, timeout=1, target=target)
    assert result == {"data": []}
    assert resolves == ["provider.example"]
    assert target.ips == ("93.184.216.34",)
    assert (("93.184.216.34", 443), 1) in connected


def test_provider_redirect_ditolak(monkeypatch):
    import http.client
    from sibertrace import ai_providers

    class Response:
        status = 302
    class Connection:
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self): return Response()
        def close(self): pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    target = ai_providers.EgressTarget("https://provider.example", "provider.example",
                                       443, ("93.184.216.34",))
    with pytest.raises(ai_providers.ProviderFetchError, match="redirect"):
        ai_providers._request_json("https://provider.example/models", headers={},
                                   timeout=1, target=target)


def test_provider_tls_hostname_tetap_diverifikasi(monkeypatch):
    import http.client
    from sibertrace import ai_providers

    wrapped = []
    class TLS:
        def create_default_context(self): return self
        def wrap_socket(self, sock, *, server_hostname):
            wrapped.append(server_hostname)
            return sock
    class Sock:
        def close(self): pass
    class Connection:
        def __init__(self, *args, **kwargs):
            self._context = kwargs["context"]
            self.timeout = kwargs["timeout"]
        def request(self, *args, **kwargs):
            sock = ai_providers.socket.create_connection(
                (target.ips[0], target.port), self.timeout)
            self._context.wrap_socket(sock, server_hostname=target.host)
        def close(self): pass
        def getresponse(self):
            class Response:
                status = 200
                def read(self, size): return b'{"data": []}'
            return Response()

    monkeypatch.setattr(ai_providers.socket, "create_connection", lambda *a, **k: Sock())
    monkeypatch.setattr(ai_providers, "ssl", TLS(), raising=False)
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    target = ai_providers.EgressTarget("https://provider.example", "provider.example",
                                       443, ("93.184.216.34",))
    ai_providers._request_json("https://provider.example/models", headers={},
                               timeout=1, target=target)
    assert wrapped == ["provider.example"]


def test_key_rotation_clear_and_profiles_isolated(app_env):
    from sibertrace.ai_secrets import SecretStore
    from sibertrace.models import AIProvider

    app, client, settings = app_env
    login(client, settings)
    one = create_provider(client, nama="Profil Satu", slug="profil-satu",
                          api_key="sk-secret-one")
    two = create_provider(client, nama="Profil Dua", slug="profil-dua",
                          api_key="sk-secret-two")
    with app.state.session_factory() as db:
        rows = {r.id: r for r in db.query(AIProvider).filter(
            AIProvider.id.in_([one["id"], two["id"]]))}
        store = SecretStore(settings.data_dir)
        assert store.decrypt(rows[one["id"]].api_key_enc) == "sk-secret-one"
        assert store.decrypt(rows[two["id"]].api_key_enc) == "sk-secret-two"
        assert rows[one["id"]].api_key_enc != rows[two["id"]].api_key_enc

    changed = client.post(f"/api/nalar/providers/{one['id']}/key",
                          json={"api_key": "sk-secret-rotated"}, headers=ORIGIN)
    assert changed.status_code == 200
    assert changed.json()["has_key"] is True
    assert changed.json()["key_fingerprint"] != one["key_fingerprint"]
    with app.state.session_factory() as db:
        row = db.get(AIProvider, one["id"])
        assert SecretStore(settings.data_dir).decrypt(row.api_key_enc) == "sk-secret-rotated"

    cleared = client.post(f"/api/nalar/providers/{one['id']}/key",
                          json={"clear": True}, headers=ORIGIN)
    assert cleared.status_code == 200
    assert cleared.json()["has_key"] is False


def test_missing_discovered_models_are_marked_not_deleted(app_env):
    from sibertrace.ai_providers import CatalogModel, upsert_models
    from sibertrace.models import AIProvider, AIModel

    app, _, settings = app_env
    with app.state.session_factory() as db:
        provider = db.query(AIProvider).filter_by(slug="urutan-model").one_or_none()
        if provider is None:
            provider = AIProvider(slug="urutan-model", nama="Urutan Model",
                                  tipe="offline", koneksi="offline",
                                  auth_mode="none", enabled=False,
                                  available=True)
            db.add(provider)
            db.flush()
        upsert_models(db, provider, [CatalogModel("simulasi-ringan"),
                                     CatalogModel("simulasi-vision")])
        db.commit()
        upsert_models(db, provider, [CatalogModel("simulasi-ringan")])
        db.commit()
        gone = db.query(AIModel).filter_by(provider_id=provider.id,
                                           model_id="simulasi-vision").one()
        assert gone.available is False
        assert db.query(AIModel).filter_by(provider_id=provider.id,
                                           model_id="simulasi-vision").count() == 1


def test_delete_provider_clears_default_and_key(app_env):
    from sibertrace.models import AIProvider, SystemSetting

    app, client, settings = app_env
    login(client, settings)
    data = create_provider(client, nama="Hapus Uji", slug="hapus-uji")
    client.post(f"/api/nalar/providers/{data['id']}/models",
                json={"model_id": "model-hapus"}, headers=ORIGIN)
    client.post(f"/api/nalar/providers/{data['id']}/default",
                json={"model_id": "model-hapus"}, headers=ORIGIN)
    response = client.delete(f"/api/nalar/providers/{data['id']}", headers=ORIGIN)
    assert response.status_code == 200
    assert response.json()["dihapus"] is True
    with app.state.session_factory() as db:
        row = db.get(AIProvider, data["id"])
        assert row.deleted_at is not None and row.enabled is False
        assert row.api_key_enc == ""
        assert db.get(SystemSetting, "ai.provider").value == "none"
        assert db.get(SystemSetting, "ai.model").value == ""
    listed = client.get("/api/nalar/providers").json()["providers"]
    assert all(p["id"] != data["id"] for p in listed)
    assert client.get(f"/api/nalar/providers/{data['id']}/models").status_code == 404


def test_usage_summary_reports_actual_rows_only(app_env):
    from sibertrace.models import AIAnalysis, Candidate

    app, client, settings = app_env
    login(client, settings)
    with app.state.session_factory() as db:
        candidate_id = db.query(Candidate.id).order_by(Candidate.id).first()[0]
        for status, token_in, token_out, latency in (
                ("sukses", 100, 20, 90), ("sukses", 300, 40, 110),
                ("error", 0, 0, 200), ("diabaikan", 0, 0, 0)):
            db.add(AIAnalysis(candidate_id=candidate_id, provider="usage-test",
                              model="m", status=status, token_in=token_in,
                              token_out=token_out, durasi_ms=latency))
        db.commit()
    response = client.get("/api/nalar/pemakaian", params={"days": 30})
    assert response.status_code == 200
    data = response.json()
    assert data["request"] >= 4
    model = next(m for m in data["per_model"] if m["provider"] == "usage-test")
    assert model["request"] == 4
    assert model["gagal"] == 1
    assert model["token_in"] == 400 and model["token_out"] == 60
    assert data["p50_ms"] > 0 and data["p95_ms"] >= data["p50_ms"]
