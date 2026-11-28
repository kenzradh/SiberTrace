"""Uji HTTP Tilik: status terpisah, impor resmi, dan API terkunci."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def tilik_client(tmp_path):
    from sibertrace.app import create_app
    from sibertrace.config import Settings
    settings = Settings(_env_file=None, data_dir=str(tmp_path / "data"),
                        profile="simulasi", rate_limit_per_min=100_000)
    app = create_app(settings, run_seed=True)
    with TestClient(app) as client:
        password = settings.credentials_path.read_text().split("\n")[1].split()[1]
        response = client.post("/api/auth/login",
                               json={"username": "admin", "password": password})
        assert response.status_code == 200
        yield client


def _post(client, path, payload):
    return client.post(path, json=payload, headers={"Origin": "http://testserver"})


def test_ringkasan_dan_status_resmi_belum_diketahui(tilik_client):
    r = tilik_client.get("/api/tilik/ringkasan")
    assert r.status_code == 200
    assert r.json()["poin_resmi"] is None
    r = tilik_client.get("/api/tilik/records?per_page=5")
    assert r.status_code == 200
    item = r.json()["items"][0]
    assert item["status_duplikasi_global"] == "belum_diketahui"
    assert item["status_verifikasi_resmi"] == "belum_diketahui"
    detail = tilik_client.get(f"/api/tilik/records/{item['candidate_id']}").json()
    assert detail["record"]["official"] is None
    assert detail["resmi"]["api"] is False
    assert detail["resmi"]["api_alasan"]


def test_periksa_impor_resmi_dan_api_terkunci(tilik_client):
    item = tilik_client.get("/api/tilik/records?per_page=1").json()["items"][0]
    cid, url = item["candidate_id"], item["url"]
    r = _post(tilik_client, f"/api/tilik/records/{cid}/periksa", {})
    assert r.status_code == 200
    assert r.json()["indikasi"] is True
    r = _post(tilik_client, "/api/tilik/official/import", {
        "format": "manual", "url": url, "status_resmi": "valid",
        "status_duplikasi": "tidak_duplikat", "sumber": "panitia-uji",
        "external_ref": f"api-{cid}"})
    assert r.status_code == 200
    assert r.json()["diimpor"] == 1
    detail = tilik_client.get(f"/api/tilik/records/{cid}").json()
    assert detail["record"]["status_verifikasi_resmi"] == "valid"
    assert detail["record"]["status_duplikasi_global"] == "tidak_duplikat"
    r = _post(tilik_client, f"/api/tilik/records/{cid}/official/check", {})
    assert r.status_code == 503


def test_impor_status_tidak_dikenal_ditolak(tilik_client):
    item = tilik_client.get("/api/tilik/records?per_page=1").json()["items"][0]
    r = _post(tilik_client, "/api/tilik/official/import", {
        "format": "manual", "url": item["url"], "status_resmi": "pasti_duplikat",
        "sumber": "uji"})
    assert r.status_code == 400
