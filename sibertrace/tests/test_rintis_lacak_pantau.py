"""Uji Rintis, Lacak/Jaring, dan Pantau pada satu bank kandidat nyata."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from sibertrace import lacak, pantau, rintis, tilik
from sibertrace.config import Settings
from sibertrace.models import (AuditLog, Candidate, Domain, DomainFact,
                               LacakEvidence, LacakRelation, PantauNotification,
                               PantauWatch, RintisRun, ScanResult, Source,
                               TilikOfficialCheck, utcnow)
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


def test_rintis_max_nol_tidak_memproses_dataset(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        result = rintis.start_run(db, settings, "fixture_domain",
                                  params={"max": 0}, queue=False)
        assert result["status"] == "selesai"
        assert result["total"] == 8
        assert result["cursor"] == 0
        assert result["diterima"] == result["ditolak"] == result["duplikat"] == 0
        assert result["candidate_ids"] == []
        assert db.scalar(select(rintis.RintisDomain.id)) is None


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


def test_backfill_izin_sumber_lama(env):
    import json
    from sibertrace.models import SystemSetting

    settings, app, _ = env
    with app.state.session_factory() as db:
        source = db.query(Source).filter_by(slug="rintis_public").one()
        source.enabled = False
        setting = db.get(SystemSetting, "rintis.sumber")
        setting.value = json.dumps({
            "public_mirror": {"allowed": True, "verified": True,
                              "license": "Izin fixture terdokumentasi"}
        })
        db.commit()
        assert rintis.reconcile_sources(db) == 1
        db.refresh(source)
        assert source.enabled is True
        assert source.tanggal_periksa_ketentuan is not None
        assert source.ketentuan == "Izin fixture terdokumentasi"


def test_backfill_tidak_mengaktifkan_tanpa_izin(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        source = db.query(Source).filter_by(slug="rintis_public").one()
        source.enabled = False
        db.commit()
        assert rintis.reconcile_sources(db) == 0
        db.refresh(source)
        assert source.enabled is False


def test_rintis_run_mati_dipulihkan_dan_bisa_dilanjutkan(env):
    import json
    from datetime import timedelta

    settings, app, _ = env
    with app.state.session_factory() as db:
        run = RintisRun(adapter="fixture_domain", mode="simulasi",
                        status="berjalan", params=json.dumps({"max": 3}),
                        cursor=1, total=3)
        db.add(run)
        db.commit()
        run_id = run.id
        run.heartbeat_at = utcnow() - timedelta(
            seconds=settings.rintis_stale_seconds + 1)
        db.commit()
        assert rintis.recover_stale_runs(
            db, stale_seconds=settings.rintis_stale_seconds) == 1
        db.refresh(run)
        assert run.status == "gagal"
        assert "terhenti" in run.error
        assert run.cursor == 1
        resumed = rintis.start_run(db, settings, resume_run_id=run_id, queue=False)
        assert resumed["status"] == "selesai"
        assert resumed["cursor"] == 3


def test_rintis_run_baru_tidak_dipulihkan(env):
    import json

    settings, app, _ = env
    with app.state.session_factory() as db:
        run = RintisRun(adapter="fixture_domain", mode="simulasi",
                        status="berjalan", params=json.dumps({"max": 1}))
        db.add(run)
        db.commit()
        assert rintis.recover_stale_runs(
            db, stale_seconds=settings.rintis_stale_seconds) == 0
        db.refresh(run)
        assert run.status == "berjalan"


def test_lacak_tidak_melewati_batas_parameter_sqlite(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        candidate, _ = _add_candidate(db, "sqlite-batch-check.example")
        blocked = set(range(candidate.id + 1, candidate.id + 33_001))
        profiles = lacak._profiles(db, [candidate], blocked)
        rows = list(lacak._candidate_batches(db, blocked, None))
        assert candidate.id in profiles
        assert any(row.id == candidate.id for batch in rows for row in batch)


def test_lacak_hasil_sama_dengan_set_blokir_kecil(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        candidate, _ = _add_candidate(db, "sqlite-small-block.example")
        assert [row.id for batch in lacak._candidate_batches(db, set(), None)
                for row in batch] == [row.id for batch in lacak._candidate_batches(
                    db, {candidate.id + 1}, None) for row in batch]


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
                                  status_verifikasi_resmi="valid",
                                  status_duplikasi_global="tidak_duplikat",
                                  status_pemblokiran_resmi="diblokir",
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
        baru, _ = _add_candidate(
            db, "lacak-review-baru.id", text=text, title_hash="judul-review",
            fingerprint=tilik.content_fingerprint(text))
        db.add(TilikOfficialCheck(candidate_id=blocked.id, url=blocked.url_asli,
                                  status_verifikasi_resmi="valid",
                                  status_duplikasi_global="tidak_duplikat",
                                  status_pemblokiran_resmi="diblokir",
                                  sumber="panitia-uji", external_ref="review-1"))
        db.commit()

        lacak.analyze(db, persist=True)
        rel = db.scalar(select(lacak.LacakRelation).where(
            lacak.LacakRelation.candidate_id == baru.id,
            lacak.LacakRelation.blocked_candidate_id == blocked.id))
        assert rel is not None
        rel.review_status = "dikonfirmasi"
        # Hanya judul yang berubah; sinyal konten tetap ada sehingga relasi
        # masih dihasilkan, tetapi buktinya berubah dan review harus direset.
        baru.title_hash = ""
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
                                  status_verifikasi_resmi="valid",
                                  status_duplikasi_global="tidak_duplikat",
                                  status_pemblokiran_resmi="diblokir",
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


def test_lacak_penolakan_kompetisi_tidak_dihitung_sebagai_blokir_resmi(env):
    _, app, _ = env
    with app.state.session_factory() as db:
        rejected, _ = _add_candidate(db, "rv007-rejected.id")
        duplicate, _ = _add_candidate(db, "rv007-duplicate.id")
        blocked, _ = _add_candidate(db, "rv007-blocked.id")
        for cand, verification, duplication, ref in (
                (rejected, "ditolak", "tidak_duplikat", "rejected"),
                (duplicate, "valid", "duplikat", "duplicate")):
            db.add(TilikOfficialCheck(
                candidate_id=cand.id, url=cand.url_asli,
                status_verifikasi_resmi=verification,
                status_duplikasi_global=duplication,
                status_pemblokiran_resmi="belum_diketahui",
                sumber="fixture",
                external_ref=f"rv007-{ref}"))
        db.add(TilikOfficialCheck(
            candidate_id=blocked.id, url=blocked.url_asli,
            status_verifikasi_resmi="valid",
            status_duplikasi_global="tidak_duplikat",
            status_pemblokiran_resmi="diblokir", sumber="fixture",
            external_ref="rv007-blocked"))
        db.commit()
        ids = lacak.blocked_ids(db)
        assert rejected.id not in ids
        assert duplicate.id not in ids
        assert blocked.id in ids
        assert blocked not in [rejected, duplicate]


def test_pantau_memisahkan_penolakan_duplikasi_dan_blokir(env):
    _, app, _ = env
    with app.state.session_factory() as db:
        rejected, _ = _add_candidate(db, "rv007-pantau-rejected.id")
        duplicate, _ = _add_candidate(db, "rv007-pantau-duplicate.id")
        blocked, _ = _add_candidate(db, "rv007-pantau-blocked.id")
        for candidate, verification, duplication, block, ref in (
                (rejected, "ditolak", "tidak_duplikat", "belum_diketahui", "reject"),
                (duplicate, "valid", "duplikat", "belum_diketahui", "duplicate"),
                (blocked, "valid", "tidak_duplikat", "diblokir", "block")):
            db.add(TilikOfficialCheck(
                candidate_id=candidate.id, url=candidate.url_asli,
                status_verifikasi_resmi=verification,
                status_duplikasi_global=duplication,
                status_pemblokiran_resmi=block,
                sumber="fixture",
                external_ref=f"rv007-pantau-{ref}"))
        db.commit()
        assert pantau.official_block_status(db, rejected.id) == "belum_diketahui"
        assert pantau.official_block_status(db, duplicate.id) == "belum_diketahui"
        assert pantau.official_block_status(db, blocked.id) == "diblokir"


def test_pantau_dan_lacak_memakai_pemblokiran_eksplisit_terbaru(env):
    _, app, _ = env
    with app.state.session_factory() as db:
        candidate, _ = _add_candidate(db, "rv007-block-status-sequence.id")
        for index, status in enumerate(("diblokir", "tidak_diblokir",
                                        "belum_diketahui")):
            db.add(TilikOfficialCheck(
                candidate_id=candidate.id, url=candidate.url_asli,
                status_verifikasi_resmi="ditolak",
                status_duplikasi_global="duplikat",
                status_pemblokiran_resmi=status,
                sumber="fixture", external_ref=f"rv007-sequence-{index}"))
        db.commit()
        assert candidate.id not in lacak.blocked_ids(db)
        assert pantau.official_block_status(db, candidate.id) == "tidak_diblokir"


def test_tilik_id_saja_resolve_ke_kandidat_dan_blokir_terbaru(env):
    _, app, _ = env
    with app.state.session_factory() as db:
        candidate, record = _add_candidate(db, "rv007-tilik-id-only.id")
        db.add(TilikOfficialCheck(
            tilik_id=record.id, url=candidate.url_asli,
            status_pemblokiran_resmi="diblokir", sumber="fixture",
            external_ref="rv007-tilik-only"))
        db.commit()
        assert candidate.id in lacak.blocked_ids(db)
        assert pantau.official_block_status(db, candidate.id) == "diblokir"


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
                                  status_pemblokiran_resmi="diblokir",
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
                                  status_pemblokiran_resmi="diblokir",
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

def test_rintis_item_gagal_menandai_run_dan_bisa_dilanjutkan(env, monkeypatch):
    settings, app, _ = env
    gagal_host = "rintis-domain-baru-simulasi.id"
    asli = rintis._accept

    def _accept_gagal(db, settings_, run, seed, host, queue):
        if seed.host == gagal_host:
            raise RuntimeError("kegagalan item sintetis")
        return asli(db, settings_, run, seed, host, queue)

    monkeypatch.setattr(rintis, "_accept", _accept_gagal)
    with app.state.session_factory() as db:
        hasil = rintis.start_run(db, settings, params={"max": 3}, queue=False)
        assert hasil["status"] == "gagal"
        assert "RuntimeError" in hasil["error"]
        assert hasil["cursor"] == 1
        run_id = hasil["run_id"]
        run = db.get(RintisRun, run_id)
        assert run.status == "gagal" and run.finished_at is not None
        assert run.diterima == 1 and run.duplikat == 0

    monkeypatch.setattr(rintis, "_accept", asli)
    with app.state.session_factory() as db:
        lanjut = rintis.start_run(db, settings, resume_run_id=run_id, queue=False)
        assert lanjut["status"] == "selesai"
        assert lanjut["cursor"] == 3
        assert lanjut["diterima"] == 3
        with pytest.raises(rintis.RintisConflict):
            rintis.start_run(db, settings, resume_run_id=run_id, queue=False)


def test_rintis_resume_diklaim_atomik(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        run = RintisRun(adapter="fixture_domain", mode="simulasi",
                        status="dijeda", params=json.dumps({"max": 1}))
        db.add(run)
        db.commit()
        run_id = run.id
        assert rintis._claim_resume(db, run_id, None) is True
        # Pemanggil dengan snapshot lama kalah klaim; run tidak diproses dua kali.
        assert rintis._claim_resume(db, run_id, None) is False
        db.refresh(run)
        assert run.status == "berjalan"


def test_pantau_run_due_diklaim_atomik(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        cand, _ = _add_candidate(db, "pantau-klaim.id")
        watch = pantau.create_watch(db, {"candidate_id": cand.id,
                                         "interval_hours": 2}, settings)
        now = utcnow()
        assert pantau._claim_watch(db, watch, now) is True
        assert pantau._claim_watch(db, watch, now) is False
        db.refresh(watch)
        assert watch.next_check_at > now


def test_pantau_limit_nol_tidak_mengklaim_pemeriksaan(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        cand, _ = _add_candidate(db, "pantau-limit-nol.id")
        watch = pantau.create_watch(db, {"candidate_id": cand.id,
                                         "interval_hours": 2}, settings)
        before = watch.next_check_at
        result = pantau.run_due(db, settings, limit=0)
        db.refresh(watch)
        assert result == {"diperiksa": 0, "gagal": 0, "terkunci": 0,
                          "notifikasi": 0, "hasil": []}
        assert watch.next_check_at == before
        assert db.scalar(select(func.count(pantau.PantauCheck.id))) == 0


def test_lacak_reset_review_hanya_saat_verdict_berubah(env):
    _, app, _ = env
    text = "slot gacor deposit minimum withdraw cepat bonus member baru"
    with app.state.session_factory() as db:
        blocked, _ = _add_candidate(
            db, "lacak-review-asli.com", text=text, title_hash="judul-review",
            fingerprint=tilik.content_fingerprint(text))
        baru, _ = _add_candidate(
            db, "lacak-review-baru.id", text=text, title_hash="judul-review",
            fingerprint=tilik.content_fingerprint(text))
        for host in (blocked.host, baru.host):
            dom = db.scalar(select(Domain).where(Domain.host == host))
            db.add(DomainFact(domain_id=dom.id, fact_type="registrasi",
                              value='{"registrant_org": "PT Review"}',
                              sumber="uji", terverifikasi=True))
        db.add(TilikOfficialCheck(candidate_id=blocked.id, url=blocked.url_asli,
                                  status_verifikasi_resmi="valid",
                                  status_duplikasi_global="tidak_duplikat",
                                  status_pemblokiran_resmi="diblokir",
                                  sumber="panitia-uji", external_ref="review-1"))
        db.commit()

        lacak.analyze(db, persist=True)
        rel = db.scalar(select(LacakRelation).where(
            LacakRelation.candidate_id == baru.id))
        assert rel.verdict == "terkait_kuat"
        rel.review_status = "disetujui"
        db.commit()

        # Data tidak berubah: keputusan manusia dipertahankan.
        lacak.analyze(db, persist=True)
        db.refresh(rel)
        assert rel.review_status == "disetujui"
        assert not db.scalars(select(AuditLog).where(
            AuditLog.modul == "lacak",
            AuditLog.aksi == "review_direset")).all()

        # Verdict turun: review manusia tidak boleh tampak masih berlaku.
        baru.title_hash = ""
        db.delete(db.scalar(select(DomainFact).where(
            DomainFact.domain_id == db.scalar(select(Domain.id).where(
                Domain.host == baru.host)))))
        db.commit()
        lacak.analyze(db, persist=True)
        db.refresh(rel)
        assert rel.verdict == "tidak_terkait"
        assert rel.review_status == "belum_direview"
        audit = db.scalars(select(AuditLog).where(
            AuditLog.modul == "lacak", AuditLog.aksi == "review_direset")).all()
        assert len(audit) == 1
        assert json.loads(audit[0].detail)["dari"] == "terkait_kuat"

def test_rintis_gagal_setelah_pipeline_tidak_meninggalkan_item_separuh(env, monkeypatch):
    settings, app, _ = env
    from sibertrace import pipeline

    asli = pipeline.start_pipeline
    panggilan = {"n": 0}

    def _pipeline_lalu_gagal(db, ids, pipeline_version=pipeline.PIPELINE_VERSION,
                             commit=True):
        # Regresi: _accept wajib menunda commit agar cursor/check ikut rollback.
        assert commit is False
        asli(db, ids, pipeline_version, commit=False)
        panggilan["n"] += 1
        if panggilan["n"] == 2:
            raise RuntimeError("gagal setelah pipeline")

    monkeypatch.setattr(pipeline, "start_pipeline", _pipeline_lalu_gagal)
    with app.state.session_factory() as db:
        hasil = rintis.start_run(db, settings, params={"max": 3}, queue=True)
        assert hasil["status"] == "gagal"
        assert hasil["cursor"] == 1
        run_id = hasil["run_id"]
        assert db.scalar(select(Candidate.id).where(
            Candidate.host == "rintis-domain-baru-simulasi.id")) is None
        assert db.scalar(select(rintis.RintisDomain.id).where(
            rintis.RintisDomain.host == "rintis-domain-baru-simulasi.id")) is None
        assert db.scalar(select(rintis.RintisCheck.id).where(
            rintis.RintisCheck.host == "rintis-domain-baru-simulasi.id")) is None

    monkeypatch.setattr(pipeline, "start_pipeline", asli)
    with app.state.session_factory() as db:
        lanjut = rintis.start_run(db, settings, resume_run_id=run_id, queue=False)
        assert lanjut["status"] == "selesai"
        assert lanjut["diterima"] == 3
        kandidat = db.scalars(select(Candidate).where(
            Candidate.host == "rintis-domain-baru-simulasi.id")).all()
        assert len(kandidat) == 1
        checks = db.scalars(select(rintis.RintisCheck).where(
            rintis.RintisCheck.host == "rintis-domain-baru-simulasi.id")).all()
        assert len(checks) == 1 and checks[0].status == "diterima"


def test_rintis_jeda_menyimpan_kandidat_kumulatif(env, monkeypatch):
    settings, app, _ = env
    asli = rintis._accept

    def _accept_lalu_jeda(db, settings_, run, seed, host, queue):
        domain, candidate_id, outcome, reason = asli(
            db, settings_, run, seed, host, queue)
        run.status = "dijeda"
        return domain, candidate_id, outcome, reason

    monkeypatch.setattr(rintis, "_accept", _accept_lalu_jeda)
    with app.state.session_factory() as db:
        hasil = rintis.start_run(db, settings, params={"max": 3}, queue=False)
        assert hasil["status"] == "dijeda"
        assert hasil["cursor"] == 1
        run_id = hasil["run_id"]
        run = db.get(RintisRun, run_id)
        awal = json.loads(run.candidate_ids or "[]")
        assert len(awal) == 1

    monkeypatch.setattr(rintis, "_accept", asli)
    with app.state.session_factory() as db:
        lanjut = rintis.start_run(db, settings, resume_run_id=run_id, queue=False)
        assert lanjut["status"] == "selesai"
        assert awal[0] in lanjut["candidate_ids"]
        assert len(lanjut["candidate_ids"]) == 3


def test_pantau_satu_gagal_tidak_menghentikan_yang_lain(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        cand_a, _ = _add_candidate(db, "pantau-gagal-a.id")
        cand_b, _ = _add_candidate(db, "pantau-gagal-b.id")
        watch_a = pantau.create_watch(db, {"candidate_id": cand_a.id,
                                           "interval_hours": 2}, settings)
        pantau.create_watch(db, {"candidate_id": cand_b.id,
                                 "interval_hours": 2}, settings)
        asli = pantau.run_check

        def _gagal(db_, settings_, watch, user_id=None):
            if watch.id == watch_a.id:
                raise RuntimeError("pemeriksaan sintetis gagal")
            return asli(db_, settings_, watch, user_id=user_id)

        monkeypatch.setattr(pantau, "run_check", _gagal)
        hasil = pantau.run_due(db, settings)
        assert hasil["diperiksa"] == 1 and hasil["gagal"] == 1
        db.refresh(watch_a)
        assert watch_a.next_check_at <= utcnow()
        assert db.scalar(select(pantau.PantauCheck.id).where(
            pantau.PantauCheck.watch_id == watch_a.id)) is None
        assert db.scalars(select(AuditLog).where(
            AuditLog.modul == "pantau",
            AuditLog.aksi == "pemeriksaan_gagal")).all()

        monkeypatch.setattr(pantau, "run_check", asli)
        ulang = pantau.run_due(db, settings)
        assert ulang["diperiksa"] == 1 and ulang["gagal"] == 0
        assert db.scalar(select(pantau.PantauCheck.id).where(
            pantau.PantauCheck.watch_id == watch_a.id)) is not None


def test_lacak_relasi_hilang_menjadi_usang(env):
    _, app, _ = env
    text = "slot gacor deposit minimum withdraw cepat bonus member baru"
    with app.state.session_factory() as db:
        blocked, _ = _add_candidate(
            db, "lacak-usang-asli.com", text=text, title_hash="judul-usang",
            fingerprint=tilik.content_fingerprint(text))
        baru, _ = _add_candidate(
            db, "lacak-usang-baru.id", text=text, title_hash="judul-usang",
            fingerprint=tilik.content_fingerprint(text))
        for host in (blocked.host, baru.host):
            dom = db.scalar(select(Domain).where(Domain.host == host))
            db.add(DomainFact(domain_id=dom.id, fact_type="registrasi",
                              value='{"registrant_org": "PT Usang"}',
                              sumber="uji", terverifikasi=True))
        check = TilikOfficialCheck(candidate_id=blocked.id, url=blocked.url_asli,
                                   status_verifikasi_resmi="ditolak",
                                   status_pemblokiran_resmi="diblokir",
                                   status_duplikasi_global="tidak_duplikat",
                                   sumber="panitia-uji", external_ref="usang-1")
        db.add(check)
        db.commit()

        lacak.analyze(db, persist=True)
        rel = db.scalar(select(LacakRelation).where(
            LacakRelation.candidate_id == baru.id))
        assert rel.verdict == "terkait_kuat"
        rel.review_status = "disetujui"
        db.commit()

        db.delete(check)
        db.commit()
        lacak.analyze(db, persist=True)
        db.refresh(rel)
        assert rel.verdict == "tidak_terkait"
        assert rel.review_status == "belum_direview"
        assert rel.evidence_score == 0 and rel.signal_groups == 0
        assert not db.scalars(select(LacakEvidence).where(
            LacakEvidence.relation_id == rel.id)).all()
        assert db.scalars(select(AuditLog).where(
            AuditLog.modul == "lacak",
            AuditLog.aksi == "relasi_usang")).all()
        jumlah_audit = len(db.scalars(select(AuditLog).where(
            AuditLog.modul == "lacak",
            AuditLog.aksi == "relasi_usang")).all())
        usang_at = rel.updated_at
        # Analisis penuh berikutnya tidak boleh menulis audit/updated_at lagi
        # untuk relasi yang sudah kanonik usang.
        lacak.analyze(db, persist=True)
        db.refresh(rel)
        assert rel.updated_at == usang_at
        assert len(db.scalars(select(AuditLog).where(
            AuditLog.modul == "lacak",
            AuditLog.aksi == "relasi_usang")).all()) == jumlah_audit

def test_rintis_gagal_setelah_terima_tidak_menyimpan_id_hantu(env, monkeypatch):
    settings, app, _ = env
    asli = rintis._record_check
    gagal = {"sudah": False}

    def _record_lalu_gagal(db, run, host, status, reason, seed, domain):
        if (host == "rintis-domain-baru-simulasi.id" and status == "diterima"
                and not gagal["sudah"]):
            gagal["sudah"] = True
            raise RuntimeError("gagal setelah append kandidat")
        return asli(db, run, host, status, reason, seed, domain)

    monkeypatch.setattr(rintis, "_record_check", _record_lalu_gagal)
    with app.state.session_factory() as db:
        hasil = rintis.start_run(db, settings, params={"max": 3}, queue=False)
        assert hasil["status"] == "gagal" and hasil["cursor"] == 1
        run_id = hasil["run_id"]
        run = db.get(RintisRun, run_id)
        assert len(json.loads(run.candidate_ids)) == 1
        # ID kandidat yang barusan di-rollback bisa dipakai baris lain; daftar
        # run tidak boleh ikut menunjuk baris baru itu.
        hantu, _ = _add_candidate(db, "pemburu-id-hantu.id")
        assert hantu.id not in json.loads(run.candidate_ids)

    monkeypatch.setattr(rintis, "_record_check", asli)
    with app.state.session_factory() as db:
        lanjut = rintis.start_run(db, settings, resume_run_id=run_id, queue=False)
        assert lanjut["status"] == "selesai" and lanjut["diterima"] == 3
        assert hantu.id not in lanjut["candidate_ids"]
        hosts = {c.host for c in db.scalars(select(Candidate).where(
            Candidate.id.in_(lanjut["candidate_ids"]))).all()}
        assert hosts == {"gamblax.co.id", "rintis-domain-baru-simulasi.id",
                         "rintis-slot-baru-simulasi.co.id"}

def test_pantau_kompensasi_gagal_tidak_menghentikan_batch(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        cand_a, _ = _add_candidate(db, "pantau-kompensasi-a.id")
        cand_b, _ = _add_candidate(db, "pantau-kompensasi-b.id")
        watch_a = pantau.create_watch(db, {"candidate_id": cand_a.id,
                                           "interval_hours": 2}, settings)
        pantau.create_watch(db, {"candidate_id": cand_b.id,
                                 "interval_hours": 2}, settings)

        def _gagal(db_, settings_, watch, user_id=None):
            if watch.id == watch_a.id:
                raise RuntimeError("pemeriksaan sintetis gagal")
            return {"watch_id": watch.id, "status": "selesai", "mode": "simulasi",
                    "result": {}, "next_check_at": utcnow().isoformat()}

        def _kompensasi_gagal(*_args, **_kwargs):
            raise RuntimeError("kompensasi sintetis gagal")

        monkeypatch.setattr(pantau, "run_check", _gagal)
        monkeypatch.setattr(pantau, "_fail_watch", _kompensasi_gagal)
        hasil = pantau.run_due(db, settings)
        assert hasil["diperiksa"] == 1 and hasil["gagal"] == 1
