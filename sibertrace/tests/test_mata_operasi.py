"""Uji Mata (analisis visual) dan Operasi (satu bank kandidat)."""
from __future__ import annotations

import hashlib
import json
import pytest
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from sibertrace import mata, operasi
from sibertrace.config import Settings
from sibertrace.models import (Candidate, Evidence, OperationEvent,
                               OperationRun, RintisDomain, TilikOfficialCheck,
                               utcnow)


@pytest.fixture
def env(tmp_path, monkeypatch):
    from sibertrace import pipeline
    from sibertrace.app import create_app

    monkeypatch.setattr(pipeline, "worker_loop", lambda app: None)
    settings = Settings(_env_file=None, data_dir=str(tmp_path / "data"),
                        profile="simulasi", rate_limit_per_min=100_000)
    app = create_app(settings, run_seed=True)
    with TestClient(app) as client:
        password = settings.credentials_path.read_text().splitlines()[1].split()[1]
        response = client.post("/api/auth/login",
                               json={"username": "admin", "password": password})
        assert response.status_code == 200
        yield settings, app, client
    app.state.session_factory.kw["bind"].dispose()


def _snapshot(db, host: str, html: str):
    cand = Candidate(url_asli=f"https://{host}/", url_normatif=f"https://{host}/",
                     host=host, path="/", dedupe_key=f"uji:{host}", simulasi=True)
    db.add(cand)
    db.flush()
    db.add(Evidence(candidate_id=cand.id, jenis="snapshot_html",
                    konten_text=html,
                    hash_sha256=hashlib.sha256(html.encode()).hexdigest(),
                    sumber=cand.url_normatif, metode="uji"))
    db.commit()
    return cand


def test_mata_ekstraksi_visual_dan_idempoten(env):
    _, app, client = env
    html = ("<html><head><title>Kasino Uji</title>"
            "<style>.btn{color:#ff0000}</style></head><body>"
            "<h1>Bonus Member</h1><img src='/a.png' alt='promo'>"
            "<p>Deposit minimum dan withdraw cepat.</p></body></html>")
    with app.state.session_factory() as db:
        cand = _snapshot(db, "mata-uji.id", html)
        hasil = mata.analyze_candidate(db, cand, store=True)
        assert hasil["status"] == "selesai"
        assert hasil["judul"] == "Kasino Uji"
        assert hasil["heading"] == ["Bonus Member"]
        assert hasil["gambar"][0]["alt"] == "promo"
        assert "#ff0000" in hasil["warna"]
        assert len(hasil["sidik_visual"]) == 16
        assert hasil["ocr"]["tersedia"] is False
        db.commit()

        kedua = mata.analyze_candidate(db, cand, store=True)
        assert kedua["sidik_visual"] == hasil["sidik_visual"]
        db.commit()
        jumlah = db.scalar(select(func.count(Evidence.id)).where(
            Evidence.candidate_id == cand.id, Evidence.jenis == "mata"))
        assert jumlah == 1

        kosong = Candidate(url_asli="https://tanpa-snapshot.id/",
                           url_normatif="https://tanpa-snapshot.id/",
                           host="tanpa-snapshot.id", path="/",
                           dedupe_key="uji:tanpa-snapshot", simulasi=True)
        db.add(kosong)
        db.commit()
        assert mata.analyze_candidate(db, kosong, store=False)["status"] == "tidak_tersedia"

        r = client.get(f"/api/mata/candidates/{cand.id}")
        assert r.status_code == 200
        assert r.json()["sidik_visual"] == hasil["sidik_visual"]


def test_mata_payload_besar_hash_sesuai_konten_tersimpan(env):
    _, app, _ = env
    with app.state.session_factory() as db:
        cand = _snapshot(db, "mata-payload-besar.id",
                         "<html><head><title>" + "A" * 20_000
                         + "</title></head><body>ok</body></html>")
        result = mata.analyze_candidate(db, cand, user_id=None, store=True)
        db.commit()
        evidence = db.scalar(select(Evidence).where(
            Evidence.candidate_id == cand.id, Evidence.jenis == "mata"))
        stored = evidence.konten_text.encode("utf-8")
        assert json.loads(stored)
        assert hashlib.sha256(stored).hexdigest() == evidence.hash_sha256


def test_mata_payload_di_atas_batas_diringkas_valid_dan_tidak_lengkap():
    data = {"judul": "J" * 400000, "heading": ["H" * 1000] * 100,
            "gambar": ["G" * 1000] * 100, "warna": ["#fff"],
            "teks": "T" * 400000, "sidik_visual": "0" * 16,
            "ocr": {"tersedia": False, "alasan": "terkunci"}}
    payload, dipotong = mata._bounded_payload(data)
    assert dipotong is True
    assert len(payload.encode()) <= mata.PAYLOAD_LIMIT
    assert json.loads(payload)["sidik_visual"] == data["sidik_visual"]


def test_mata_tidak_menganggap_bukti_lama_terpotong_idempoten(env):
    _, app, _ = env
    with app.state.session_factory() as db:
        cand = _snapshot(db, "mata-legacy-truncated.id",
                         "<html><head><title>" + "B" * 20_000
                         + "</title></head><body>ok</body></html>")
        hasil = mata.extract(mata._latest_html(db, cand))
        payload = json.dumps(hasil, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        legacy = Evidence(candidate_id=cand.id, jenis="mata",
                          judul="legacy", konten_text=payload[:12000],
                          hash_sha256=digest, sumber=cand.url_normatif,
                          metode="analisis_html_lokal")
        db.add(legacy)
        db.commit()

        mata.analyze_candidate(db, cand, store=True)
        db.commit()
        mata.analyze_candidate(db, cand, store=True)
        db.commit()
        evidence = db.scalars(select(Evidence).where(
            Evidence.candidate_id == cand.id, Evidence.jenis == "mata")
            .order_by(Evidence.id)).all()
        assert len(evidence) == 2
        assert evidence[0].konten_text == payload[:12000]
        assert json.loads(evidence[1].konten_text) == hasil
        assert hashlib.sha256(evidence[1].konten_text.encode()).hexdigest() == \
            evidence[1].hash_sha256
        assert len(evidence[1].konten_text.encode("utf-8")) > 12_000


def test_operasi_satu_bank_dan_siklus_terbatas(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        blocked = db.scalar(select(Candidate).where(Candidate.host == "gamblax.co.id"))
        assert blocked is not None
        db.add(TilikOfficialCheck(candidate_id=blocked.id, url=blocked.url_asli,
                                  status_verifikasi_resmi="ditolak",
                                  status_duplikasi_global="tidak_duplikat",
                                  sumber="panitia-uji", external_ref="operasi-1",
                                  diperiksa_at=utcnow()))
        db.commit()

        before = db.scalar(select(func.count(Candidate.id)))
        op = operasi.create(db, {
            "nama": "Operasi Uji",
            "config": {"mesin": {"impor": False, "pantau": False},
                       "rintis_adapter": "fixture_domain"},
            "limits": {"max_rintis_per_siklus": 2,
                       "max_kandidat_per_siklus": 20,
                       "max_jobs_per_siklus": 80},
        }, settings)
        assert op.status == "draf"

        hasil = operasi.run_cycle(db, settings, op.id)
        assert hasil["siklus"] == 1
        data = hasil["operation"]
        assert data["status"] == "berjalan"
        assert data["stats"]["rintis_diterima"] >= 1
        assert data["checkpoint"]["rintis_terakhir"] == 2
        after = db.scalar(select(func.count(Candidate.id)))
        assert after > before
        assert db.scalar(select(func.count(RintisDomain.id))) >= 1
        assert db.scalar(select(func.count(OperationEvent.id)).where(
            OperationEvent.operation_id == op.id)) >= 4

        detail = operasi.detail(db, op.id)
        stages = {e["stage"] for e in detail["events"]}
        assert {"mulai", "rintis", "saring_sisir_nalar_jejak_bukti",
                "sidik_tilik_lapor"} <= stages
        terima = next(e for e in detail["events"] if e["stage"] == "sidik_tilik_lapor")
        assert terima["status"] == "menunggu_manusia"
        assert terima["detail"]["tilik"] >= 1

        kedua = operasi.run_cycle(db, settings, op.id)
        assert kedua["operation"]["checkpoint"]["rintis_terakhir"] == 4
        ketiga = operasi.run_cycle(db, settings, op.id)
        assert ketiga["operation"]["checkpoint"]["rintis_terakhir"] == 6

        operasi.set_status(db, op.id, "dihentikan")
        with pytest.raises(operasi.OperationError):
            operasi.run_cycle(db, settings, op.id)

        # Tidak ada bank kandidat kedua: semua temuan operasi ada di Candidate.
        assert db.scalar(select(func.count(Candidate.id))) == after


def test_operasi_gagal_rintis_tidak_menyelesaikan_tahap(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op = operasi.create(db, {
            "nama": "Operasi Rintis Gagal",
            "config": {"mesin": {"rintis": True, "impor": False,
                                  "pipeline": False, "mata": False,
                                  "lacak": False, "pantau": False}},
        }, settings)

        def failed_run(*args, **kwargs):
            return {"run_id": 987, "status": "gagal", "error": "fixture"}

        monkeypatch.setattr(operasi.rintis, "start_run", failed_run)
        with pytest.raises(operasi.OperationError, match="Rintis gagal"):
            operasi.run_cycle(db, settings, op.id)
        detail = operasi.detail(db, op.id)
        assert detail["status"] == "gagal"
        assert detail["checkpoint"].get("rintis_terakhir", 0) == 0
        rintis_events = [e["status"] for e in detail["events"]
                         if e["stage"] == "rintis"]
        assert rintis_events == ["gagal", "berjalan"]
        assert not any(e["stage"] == "saring_sisir_nalar_jejak_bukti"
                       for e in detail["events"])


def test_operasi_pause_dari_rintis_tetap_jeda_dan_simpan_cursor(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op = operasi.create(db, {
            "nama": "Operasi Rintis Jeda",
            "config": {"mesin": {"rintis": True, "impor": False,
                                  "pipeline": False, "mata": False,
                                  "lacak": False, "pantau": False}},
            "limits": {"max_rintis_per_siklus": 2},
        }, settings)
        original = operasi.rintis.start_run

        def pause_run(db_, settings_, *args, **kwargs):
            result = original(db_, settings_, *args, **kwargs)
            return {**result, "status": "dijeda", "cursor": 1}

        monkeypatch.setattr(operasi.rintis, "start_run", pause_run)
        result = operasi.run_cycle(db, settings, op.id)
        events = operasi.detail(db, op.id)["events"]
        assert result["operation"]["status"] == "dijeda"
        assert result["operation"]["checkpoint"]["rintis_terakhir"] == 1
        assert any(e["stage"] == "rintis" and e["status"] == "dijeda"
                   for e in events)
        rintis_events = [e["status"] for e in events if e["stage"] == "rintis"]
        assert rintis_events == ["dijeda", "berjalan"]
        assert not any(e["stage"] == "siklus" and e["status"] == "selesai"
                       for e in events)


def test_operasi_retry_menghapus_metadata_gagal_saat_mulai(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op = operasi.create(db, {
            "nama": "Operasi Retry",
            "config": {"mesin": {"rintis": True, "impor": False,
                                  "pipeline": False, "mata": False,
                                  "lacak": False, "pantau": False}},
        }, settings)

        monkeypatch.setattr(operasi.rintis, "start_run",
                            lambda *a, **kw: {"status": "gagal", "error": "uji"})
        with pytest.raises(operasi.OperationError):
            operasi.run_cycle(db, settings, op.id)

        monkeypatch.setattr(operasi.rintis, "start_run",
                            lambda *a, **kw: {"status": "selesai", "cursor": 0})
        operasi.run_cycle(db, settings, op.id)
        detail = operasi.detail(db, op.id)
        assert detail["status"] == "berjalan"
        assert detail["error"] is None
        assert detail["finished_at"] is None


def test_operasi_impor_mode_nyata_dan_checkpoint_jeda(env, monkeypatch):
    settings, app, _ = env
    real = SimpleNamespace(profile="investigasi", data_dir=settings.data_dir)
    with app.state.session_factory() as db:
        op = operasi.create(db, {
            "nama": "Operasi Nyata",
            "config": {"mesin": {"rintis": False, "impor": True,
                                 "pipeline": False, "mata": False,
                                 "lacak": False, "pantau": False},
                       "impor_urls": ["https://operasi-nyata-uji.id/"]},
        }, real)
        hasil = operasi.run_cycle(db, real, op.id)
        assert hasil["operation"]["stats"]["impor_dibuat"] == 1
        cand = db.scalar(select(Candidate).where(
            Candidate.host == "operasi-nyata-uji.id"))
        assert cand is not None and cand.simulasi is False

        op2 = operasi.create(db, {
            "nama": "Operasi Jeda",
            "config": {"mesin": {"impor": False, "pipeline": False,
                                 "mata": False, "lacak": False,
                                 "pantau": False},
                       "rintis_adapter": "fixture_domain"},
            "limits": {"max_rintis_per_siklus": 2},
        }, settings)
        original = operasi.rintis.start_run

        def pause_after(db_, settings_, *args, **kwargs):
            hasil_rintis = original(db_, settings_, *args, **kwargs)
            row = db_.get(OperationRun, op2.id)
            row.status = "dijeda"
            db_.commit()
            return hasil_rintis

        monkeypatch.setattr(operasi.rintis, "start_run", pause_after)
        jeda = operasi.run_cycle(db, settings, op2.id)
        assert jeda["operation"]["status"] == "dijeda"
        assert jeda["operation"]["checkpoint"]["siklus"] == 1
        assert jeda["operation"]["checkpoint"]["rintis_terakhir"] == 2

        monkeypatch.setattr(operasi.rintis, "start_run", original)
        operasi.set_status(db, op2.id, "berjalan")
        lanjut = operasi.run_cycle(db, settings, op2.id)
        assert lanjut["operation"]["checkpoint"]["siklus"] == 2
        assert lanjut["operation"]["checkpoint"]["rintis_terakhir"] == 4
