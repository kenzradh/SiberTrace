"""Uji Rintis, Lacak/Jaring, dan Pantau pada satu bank kandidat nyata."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from sibertrace import lacak, pantau, rintis, tilik
from sibertrace.config import Settings
from sibertrace.models import (Candidate, Domain, DomainFact, PantauNotification,
                               ScanResult, Source, TilikOfficialCheck, utcnow)
from sibertrace.urls import dedupe_key, normalize_url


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


def _add_candidate(db, host: str, text: str = "", title_hash: str = "",
                   fingerprint: str = "") -> tuple[Candidate, object]:
    url = f"https://{host}/halaman"
    cand = Candidate(url_asli=url, url_normatif=normalize_url(url), host=host,
                     path="/halaman", dedupe_key=dedupe_key(url), simulasi=True,
                     status="kandidat_baru")
    db.add(cand)
    db.flush()
    if text:
        db.add(ScanResult(candidate_id=cand.id, stage="sisir",
                          data='{"judul": "uji", "teks": "%s"}' % text))
    if title_hash:
        cand.title_hash = title_hash
    rec = tilik.ensure_record(db, cand)
    rec.content_fingerprint = fingerprint
    rec.last_internal_check_at = utcnow()
    if host:
        db.add(Domain(host=host))
    db.commit()
    return cand, rec


def _post(client, path, payload=None):
    return client.post(path, json=payload or {},
                       headers={"Origin": "http://testserver"})


def test_rintis_menemukan_domain_dan_provenance(env):
    _, app, client = env
    response = _post(client, "/api/rintis/run",
                     {"adapter": "fixture_domain", "queue": False})
    assert response.status_code == 200, response.text
    hasil = response.json()
    assert hasil["status"] == "selesai"
    assert hasil["diterima"] >= 3
    assert hasil["ditolak"] >= 1
    assert hasil["duplikat"] >= 1
    assert hasil["total"] == 8

    with app.state.session_factory() as db:
        domains = rintis.list_domains(db)
        hosts = {row["host"] for row in domains["items"]}
        assert "rintis-domain-baru-simulasi.id" in hosts
        assert "rintis-slot-baru-simulasi.co.id" in hosts
        assert "rintis-kasino-baru-simulasi.id" in hosts
        assert "rintis-tanpa-registrasi-simulasi.id" in hosts
        assert "domain pemerintah.go.id" not in hosts
        slot = next(row for row in domains["items"]
                    if row["host"] == "rintis-slot-baru-simulasi.co.id")
        assert slot["registration_date"] == "2026-11-01"
        assert slot["provenance"]["sumber"] == "fixture_domain"
        assert slot["provenance"]["ref"] == "fixture:domain:001"
        assert slot["candidate_id"] is not None
        riwayat = rintis.history(db)
        assert any(row["status"] == "ditolak" for row in riwayat["items"])
        assert any(row["status"] == "duplikat" for row in riwayat["items"])
        # Domain discovery bukan sekadar rekaman Tilik: bank kandidat ikut bertambah.
        assert db.scalar(select(Candidate.id).where(
            Candidate.host == "rintis-slot-baru-simulasi.co.id")) is not None


def test_rintis_sumber_publik_terkunci_dan_path_dibatasi(env):
    _, app, client = env
    response = _post(client, "/api/rintis/run",
                     {"adapter": "public_mirror", "queue": False})
    assert response.status_code == 403

    response = _post(client, "/api/rintis/run", {
        "adapter": "fixture_domain", "queue": False,
        "params": {"path": "/etc/passwd"}})
    assert response.status_code == 200
    assert response.json()["status"] == "gagal"
    assert "fixture" in response.json()["error"]

    response = _post(client, "/api/rintis/sumber/public_mirror/izin", {
        "allowed": True, "verified": False, "license": "uji"})
    assert response.status_code == 400

    with app.state.session_factory() as db:
        assert db.scalar(select(rintis.RintisRun.id).where(
            rintis.RintisRun.adapter == "public_mirror")) is None


def test_rintis_public_mirror_izin_membuka_sumber_dan_kuota(env):
    settings, app, client = env
    mirror = Path(settings.data_dir) / "rintis_mirror.json"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(json.dumps({"domains": [
        {"host": "rintis-mirror-baru.id", "source_ref": "mirror:1",
         "license": "lisensi-uji", "registration_date": "2026-11-02"}]}),
        encoding="utf-8")

    response = _post(client, "/api/rintis/sumber/public_mirror/izin", {
        "allowed": True, "verified": True, "license": "lisensi-uji"})
    assert response.status_code == 200, response.text
    assert response.json()["sumber"] == {
        "slug": "rintis_public", "enabled": True}

    response = _post(client, "/api/rintis/run", {
        "adapter": "public_mirror", "queue": False})
    assert response.status_code == 200, response.text
    hasil = response.json()
    assert hasil["status"] == "selesai"
    assert hasil["diterima"] == 1
    assert hasil["ditolak"] == 0
    with app.state.session_factory() as db:
        source = db.scalar(select(Source).where(Source.slug == "rintis_public"))
        assert source.enabled is True
        assert source.tanggal_periksa_ketentuan is not None
        assert db.scalar(select(Candidate.id).where(
            Candidate.host == "rintis-mirror-baru.id")) is not None
        source.kuota_harian = 0
        db.commit()

    mirror.write_text(json.dumps({"domains": [
        {"host": "rintis-mirror-baru.id", "source_ref": "mirror:1"},
        {"host": "rintis-mirror-kuota.id", "source_ref": "mirror:2"}]}),
        encoding="utf-8")
    hasil = _post(client, "/api/rintis/run", {
        "adapter": "public_mirror", "queue": False}).json()
    assert hasil["diterima"] == 0
    assert hasil["ditolak"] == 1
    with app.state.session_factory() as db:
        check = db.scalar(select(rintis.RintisCheck).where(
            rintis.RintisCheck.host == "rintis-mirror-kuota.id"))
        assert check.status == "ditolak"
        assert "kuota" in check.reason


def test_lacak_skor_terpisah_dan_jaring_berbukti(env):
    _, app, _ = env
    text = "slot gacor deposit minimum withdraw cepat bonus member baru"
    fingerprint = tilik.content_fingerprint(text)
    with app.state.session_factory() as db:
        blocked, rec_b = _add_candidate(
            db, "lacak-asli.com", text=text, title_hash="judul-mirip",
            fingerprint=fingerprint)
        baru, rec_n = _add_candidate(
            db, "lacak-asll.id", text=text, title_hash="judul-mirip",
            fingerprint=fingerprint)
        tunggal, _ = _add_candidate(
            db, "lacak-tunggal.net", title_hash="judul-mirip")
        for host, org in ((blocked.host, "PT Sama"), (baru.host, "PT Sama"),
                          (tunggal.host, "")):
            dom = db.scalar(select(Domain).where(Domain.host == host))
            if dom is not None and org:
                db.add(DomainFact(domain_id=dom.id, fact_type="registrasi",
                                  value='{"registrant_org": "%s"}' % org,
                                  sumber="uji", terverifikasi=True))
        db.add(TilikOfficialCheck(candidate_id=blocked.id, url=blocked.url_asli,
                                  status_verifikasi_resmi="ditolak",
                                  status_duplikasi_global="tidak_duplikat",
                                  sumber="panitia-uji", external_ref="lacak-1"))
        db.commit()

        hasil = lacak.analyze(db, persist=True)
        assert hasil["terkait_kuat"] >= 1
        rel = next(row for row in hasil["relasi"]
                   if row["candidate_id"] == baru.id)
        assert rel["relationship_score"] >= 0.60
        assert rel["evidence_score"] >= 0.45
        assert rel["signal_groups"] >= 2
        assert rel["risk_score"] > 0
        kode = {s["kode"] for s in rel["signals"]}
        assert {"nama_mirip", "judul_sama", "konten_mirip",
                "registran_sama"} <= kode
        assert rel["evidence"]
        assert all(e["hash"] for e in rel["evidence"])

        weak = [row for row in hasil["relasi"]
                if row["candidate_id"] == tunggal.id]
        assert weak and all(row["verdict"] != "terkait_kuat" for row in weak)

        graph = lacak.graph(db)
        assert graph["edges"]
        assert {node["jenis"] for node in graph["nodes"]} >= {
            "kandidat", "diblokir_resmi"}
        assert any(edge["from"] == baru.id and edge["to"] == blocked.id
                   for edge in graph["edges"])


def test_lacak_review_direset_saat_bukti_berubah_dan_relasi_usang(env):
    _, app, _ = env
    text = "slot gacor deposit minimum withdraw cepat bonus member baru"
    with app.state.session_factory() as db:
        blocked, _ = _add_candidate(
            db, "lacak-review-asli.com", text=text, title_hash="judul-review",
            fingerprint=tilik.content_fingerprint(text))
        baru, rec = _add_candidate(
            db, "lacak-review-baru.id", text=text, title_hash="judul-review",
            fingerprint=tilik.content_fingerprint(text))
        db.add(TilikOfficialCheck(candidate_id=blocked.id, url=blocked.url_asli,
                                  status_verifikasi_resmi="ditolak",
                                  status_duplikasi_global="tidak_duplikat",
                                  sumber="panitia-uji", external_ref="review-1"))
        db.commit()

        lacak.analyze(db, persist=True)
        rel = db.scalar(select(lacak.LacakRelation).where(
            lacak.LacakRelation.candidate_id == baru.id,
            lacak.LacakRelation.blocked_candidate_id == blocked.id))
        assert rel is not None
        rel.review_status = "dikonfirmasi"
        baru.title_hash = ""
        rec.content_fingerprint = ""
        db.execute(delete(ScanResult).where(ScanResult.candidate_id == baru.id))
        db.commit()

        lacak.analyze(db, persist=True)
        db.refresh(rel)
        assert rel.review_status == "belum_direview"
        assert all(s["kode"] != "judul_sama"
                   for s in json.loads(rel.signals))

        db.execute(delete(TilikOfficialCheck).where(
            TilikOfficialCheck.candidate_id == blocked.id))
        db.commit()
        hasil = lacak.analyze(db, persist=True)
        assert hasil["usang"] >= 1
        db.refresh(rel)
        assert rel.verdict == "tidak_terkait"
        assert rel.review_status == "belum_direview"
        assert rel.signal_groups == 0
        assert db.scalar(select(lacak.LacakEvidence.id).where(
            lacak.LacakEvidence.relation_id == rel.id)) is None


def test_lacak_analisis_memakai_batch_keyset(env, monkeypatch):
    _, app, _ = env
    with app.state.session_factory() as db:
        blocked, _ = _add_candidate(db, "lacak-batch-asli.com")
        db.add(TilikOfficialCheck(candidate_id=blocked.id, url=blocked.url_asli,
                                  status_verifikasi_resmi="ditolak",
                                  status_duplikasi_global="tidak_duplikat",
                                  sumber="panitia-uji", external_ref="batch-1"))
        for i in range(4):
            _add_candidate(db, f"lacak-batch-{i}.id")
        db.commit()

        calls = []
        original = lacak._profiles

        def counted(db_, rows, blocked_):
            calls.append(len(rows))
            return original(db_, rows, blocked_)

        monkeypatch.setattr(lacak, "_profiles", counted)
        monkeypatch.setattr(lacak, "LACAK_BATCH_SIZE", 2)
        lacak.analyze(db, persist=False)
        assert calls[0] == 1
        assert max(calls[1:]) == 2
        assert calls[1:].count(2) >= 2


def test_pantau_host_only_mengikat_kandidat_yang_sudah_ada(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        cand = db.scalar(select(Candidate).where(Candidate.host == "gamblax.co.id"))
        assert cand is not None
        watch = pantau.create_watch(
            db, {"host": "gamblax.co.id", "interval_hours": 2}, settings)
        assert watch.candidate_id == cand.id
        assert watch.target_type == "kandidat"
        db.add(TilikOfficialCheck(candidate_id=cand.id, url=cand.url_asli,
                                  status_verifikasi_resmi="ditolak",
                                  status_duplikasi_global="tidak_duplikat",
                                  sumber="panitia-uji", external_ref="host-1"))
        db.commit()
        hasil = pantau.run_check(db, settings, watch)
        assert hasil["status"] == "selesai"
        assert hasil["result"]["kandidat_id"] == cand.id
        assert hasil["result"]["perubahan_status"] is True

        kosong = pantau.create_watch(
            db, {"host": "belum-ada-pantau.id", "interval_hours": 2}, settings)
        hasil = pantau.run_check(db, settings, kosong)
        assert hasil["status"] == "belum_ada"

        dijalankan = pantau.run_due(db, settings)
        assert "terkunci" in dijalankan and "notifikasi" in dijalankan


def test_pantau_jadwal_notifikasi_pause_arsip_dan_audit(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        cand, _ = _add_candidate(db, "pantau-uji.id")
        case = pantau.create_case(db, {"judul": "Kasus Uji", "prioritas": 1})
        watch = pantau.create_watch(db, {
            "candidate_id": cand.id, "case_id": case.id,
            "alasan": "uji jadwal", "interval_hours": 2}, settings)
        assert watch.next_check_at is not None

        db.add(TilikOfficialCheck(candidate_id=cand.id, url=cand.url_asli,
                                  status_verifikasi_resmi="ditolak",
                                  status_duplikasi_global="tidak_duplikat",
                                  sumber="panitia-uji", external_ref="pantau-1"))
        db.commit()

        hasil = pantau.run_check(db, settings, watch)
        assert hasil["status"] == "selesai"
        assert hasil["result"]["perubahan_status"] is True
        notif = db.scalars(select(PantauNotification).where(
            PantauNotification.watch_id == watch.id)).all()
        assert any(n.level == "high" for n in notif)

        detail = pantau.detail(db, watch.id)
        assert detail["riwayat"]["kandidat"]["id"] == cand.id
        assert detail["riwayat"]["pemeriksaan"]
        assert detail["pantauan"]["official_block_status"] == "diblokir"

        pantau.set_watch_status(db, watch.id, "dijeda")
        assert pantau.run_due(db, settings)["diperiksa"] == 0
        pantau.set_watch_status(db, watch.id, "aktif")
        assert pantau.run_due(db, settings)["diperiksa"] == 1

        pantau.set_case_status(db, case.id, "diarsipkan")
        db.refresh(watch)
        assert watch.status == "diarsipkan"
        with pytest.raises(pantau.PantauError):
            pantau.set_case_status(db, case.id, "terbuka")

        unread = pantau.notifications(db, status="baru")["items"]
        assert unread
        pantau.mark_notification(db, unread[0]["id"])

        locked = pantau.create_watch(db, {"candidate_id": cand.id}, settings)
        hasil = pantau.run_check(db, SimpleNamespace(profile="investigasi"), locked)
        assert hasil["status"] == "terkunci"
