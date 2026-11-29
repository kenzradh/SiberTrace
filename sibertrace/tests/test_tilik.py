"""Uji Tilik: dedup berlapis, prioritas, klaim atomik, resmi, dan integritas."""
from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from sibertrace import tilik, tilik_official
from sibertrace.config import Settings
from sibertrace.db import make_engine, new_session_factory
from sibertrace.models import (Candidate, Evidence, Investigation, Report, ReportItem,
                               ScanResult, SystemSetting, TilikOfficialCheck,
                               TilikRecord, TilikSubmissionEvent, User, utcnow)
from sibertrace.rekam import enable_append_only
from sibertrace.urls import dedupe_key, normalize_url


@pytest.fixture
def env(tmp_path):
    settings = Settings(_env_file=None, data_dir=str(tmp_path / "data"),
                        profile="simulasi", rate_limit_per_min=100_000)
    engine = make_engine(str(settings.db_path))
    enable_append_only(engine)
    from alembic import command
    from sibertrace.app import _alembic_cfg
    command.upgrade(_alembic_cfg(settings), "head")
    factory = new_session_factory(engine)
    db = factory()
    from sibertrace.seed import seed
    seed(db, settings, run_pipeline=False)
    users = []
    for name in ("uji_reviewer", "uji_operator", "uji_operator2"):
        user = User(name, "Rahasia!123", "reviewer" if name == "uji_reviewer" else "operator")
        db.add(user)
        users.append(user)
    db.commit()
    yield settings, db, users
    db.close()
    engine.dispose()


def test_0007_migration_upgrades_existing_tilik_schema(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    settings = Settings(_env_file=None, data_dir=str(tmp_path / "upgrade"),
                        profile="simulasi")
    engine = make_engine(str(settings.db_path))
    try:
        config = Config("sibertrace/alembic.ini")
        config.set_main_option("script_location", "sibertrace/alembic")
        config.set_main_option(
            "sqlalchemy.url", f"sqlite:///{settings.db_path}".replace("%", "%%"))
        command.upgrade(config, "0006_tilik_official_ref_unique")
        before = inspect(engine)
        assert "status_pemblokiran_resmi" not in {
            column["name"] for column in before.get_columns("tilik_official_checks")}
        assert "status_pemblokiran_resmi" not in {
            column["name"] for column in before.get_columns("tilik_records")}

        command.upgrade(config, "head")
        after = inspect(engine)
        for table in ("tilik_official_checks", "tilik_records"):
            columns = {column["name"]: column for column in after.get_columns(table)}
            assert columns["status_pemblokiran_resmi"]["nullable"] is False
            assert "ix_%s_status_pemblokiran_resmi" % table not in {
                index["name"] for index in after.get_indexes(table)}
            with engine.connect() as connection:
                value = connection.exec_driver_sql(
                    f"SELECT status_pemblokiran_resmi FROM {table} LIMIT 1").scalar()
                assert value is None or value == "belum_diketahui"
        assert TilikRecord.__table__.c.status_pemblokiran_resmi.index is not True
    finally:
        engine.dispose()


def _add(db, url: str, text: str = "", user=None, status: str = "kandidat_baru",
         simulasi: bool = True, key_suffix: str = "") -> tuple[Candidate, TilikRecord]:
    key = dedupe_key(url) + key_suffix
    cand = Candidate(url_asli=url, url_normatif=normalize_url(url),
                     host=normalize_url(url).split("/")[2], path="/" + url.split("/", 3)[-1],
                     dedupe_key=key, simulasi=simulasi, status=status)
    db.add(cand)
    db.flush()
    if text:
        db.add(ScanResult(candidate_id=cand.id, stage="sisir",
                          data=json.dumps({"judul": text, "teks": text})))
    db.flush()
    rec = tilik.ensure_record(db, cand, user_id=user.id if user else None, sumber="uji")
    db.commit()
    return cand, rec


def _ready_send(db, rec, user):
    rec.status_investigasi = "siap_dikirim"
    rec.status_review = "disetujui"
    rec.status_pengiriman = "belum_dikirim"
    cand = db.get(Candidate, rec.candidate_id)
    if cand is not None:
        cand.status = "disetujui_dilaporkan"
    db.commit()


def _valid_bukti(db, cand, user, text="bukti sah"):
    inv = Investigation(candidate_id=cand.id, pipeline_version=1,
                        started_at=utcnow(), finished_at=utcnow())
    ev = Evidence(candidate_id=cand.id, jenis="teks", judul="uji",
                  konten_text=text, hash_sha256=hashlib.sha256(text.encode()).hexdigest(),
                  sumber=cand.url_normatif, lengkap=True, pipeline_version=1)
    db.add_all([inv, ev])
    db.commit()
    return ev


def test_dedup_exact_normalized_kompetisi(env):
    _, db, users = env
    cand, _ = _add(db, "https://lapis.example/a/b")
    _add(db, cand.url_asli, key_suffix="-exact")
    _add(db, "https://lapis.example/a/b?utm_source=uji", key_suffix="-norm")
    ketiga, _ = _add(db, "https://lapis.example/A/B", key_suffix="-komp")
    # Simulasikan data lama yang belum dijaga indeks unik Saring.
    db.execute(text("DROP INDEX IF EXISTS ix_candidates_dedupe_key"))
    ketiga.dedupe_key = dedupe_key(cand.url_asli)
    db.commit()
    hasil = tilik.check_duplicates(db, cand, user_id=users[1].id)
    assert hasil["verdict"] == "duplikat_aturan_kompetisi"
    assert hasil["exact"]
    assert hasil["normalized"]
    assert hasil["duplikasi_aturan_kompetisi"]
    assert hasil["indikasi"] is True
    assert "bukan keputusan panitia" in hasil["catatan"]


def test_dedup_kemiripan_konten_dan_lintas_anggota(env):
    _, db, users = env
    teks = "situs judi online dengan bonus deposit harian dan layanan pelanggan"
    cand, rec = _add(db, "https://konten-a.example/", text=teks, user=users[0])
    tilik.record_observation(db, cand, users[2].id, sumber="uji")
    db.commit()
    _add(db, "https://konten-b.example/", text=teks)
    hasil = tilik.check_duplicates(db, cand, user_id=users[1].id)
    assert hasil["kemiripan_konten"]
    assert any(row["candidate_id"] == cand.id for row in hasil["cross_member"])
    assert hasil["verdict"] == "kemiripan_konten"


def test_dedup_laporan_historis_dan_prioritas(env):
    _, db, users = env
    cand, rec = _add(db, "https://riwayat.example/x")
    report = Report(judul="Laporan lama", dibuat_oleh=users[0].id, status="draft")
    db.add(report)
    db.flush()
    db.add(ReportItem(report_id=report.id, candidate_id=cand.id, url=cand.url_normatif))
    db.commit()
    hasil = tilik.check_duplicates(db, cand, user_id=users[0].id)
    assert hasil["historical_reports"]
    assert hasil["verdict"] == "perlu_review"
    assert 0 <= rec.priority_score <= 100
    components = json.loads(rec.priority_components)
    assert set(components["skor"]) >= {"risk", "evidence", "freshness", "duplicate_risk"}


def test_prioritas_bobot_dapat_dikonfigurasi(env):
    settings, db, users = env
    cand, rec = _add(db, "https://bobot.example/")
    from sibertrace.models import SystemSetting
    row = db.get(SystemSetting, "tilik.weights")
    row.value = json.dumps({
        "risk": 1, "evidence": 0, "freshness": 0, "relationship": 0,
        "review": 0, "official": 0, "duplicate_risk": 0})
    db.commit()
    tilik.refresh_priority(db, rec, cand)
    assert rec.priority_components
    assert tilik._weights(db)["risk"] == 1.0


def test_klaim_atomik_dan_pelepasan(env):
    _, db, users = env
    cand, rec = _add(db, "https://klaim.example/")
    _ready_send(db, rec, users[1])
    tilik.claim_submission(db, rec, users[1].id, profile="simulasi")
    assert rec.status_pengiriman == "sedang_dikirim_operator"
    with pytest.raises(tilik.TilikConflict):
        tilik.claim_submission(db, rec, users[2].id, profile="simulasi")
    tilik.release_submission(db, rec, users[1].id)
    assert rec.claimed_by is None
    tilik.claim_submission(db, rec, users[2].id, profile="simulasi")
    assert rec.claimed_by == users[2].id


def test_klaim_bersamaan_satu_pemenang(env):
    settings, db, users = env
    _, rec = _add(db, "https://balapan.example/")
    _ready_send(db, rec, users[1])
    import threading
    barrier = threading.Barrier(2)
    hasil = []

    def run(uid):
        engine = make_engine(str(settings.db_path))
        session = new_session_factory(engine)()
        try:
            target = session.get(TilikRecord, rec.id)
            barrier.wait(timeout=10)
            try:
                tilik.claim_submission(session, target, uid, profile="simulasi")
                hasil.append("ok")
            except tilik.TilikConflict:
                hasil.append("konflik")
        finally:
            session.close()
            engine.dispose()

    threads = [threading.Thread(target=run, args=(u.id,)) for u in users[1:]]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert sorted(hasil) == ["konflik", "ok"]


def test_idempotensi_dan_kirim_ganda(env):
    _, db, users = env
    cand, rec = _add(db, "https://kirim.example/")
    _valid_bukti(db, cand, users[0])
    _ready_send(db, rec, users[1])
    tilik.claim_submission(db, rec, users[1].id, profile="simulasi")
    pertama = tilik.record_submission(db, rec, users[1].id, "kunci-unik-001", "terkirim", profile="simulasi")
    assert pertama["idempotent"] is False
    ulang = tilik.record_submission(db, rec, users[1].id, "kunci-unik-001", "terkirim", profile="simulasi")
    assert ulang["idempotent"] is True
    assert rec.status_pengiriman == "dikirim_manual"
    with pytest.raises(tilik.TilikConflict):
        tilik.claim_submission(db, rec, users[2].id, profile="simulasi")
    rec.claimed_by = users[1].id
    rec.claimed_until = utcnow().replace(year=utcnow().year + 1)
    rec.status_pengiriman = "sedang_dikirim_operator"
    db.commit()
    with pytest.raises(tilik.TilikConflict):
        tilik.record_submission(db, rec, users[1].id, "kunci-unik-002", "terkirim", profile="simulasi")
    assert db.scalar(select(TilikSubmissionEvent.id).where(
        TilikSubmissionEvent.idempotency_key == "kunci-unik-002")) is None


def test_status_resmi_belum_diketahui_dan_api_terkunci(env):
    settings, db, users = env
    cand, rec = _add(db, "https://resmi.example/")
    assert rec.status_verifikasi_resmi == "belum_diketahui"
    assert rec.status_duplikasi_global == "belum_diketahui"
    detail = tilik.serialize_record(db, rec)
    assert detail["official"] is None
    status = tilik_official.availability(db, settings)
    assert status["api"] is False
    assert "belum diaktifkan" in status["api_alasan"]
    with pytest.raises(tilik.TilikNotAvailable):
        tilik_official.check_api(db, settings, rec)


def test_impor_resmi_dan_idempoten(env):
    settings, db, users = env
    cand, rec = _add(db, "https://impor.example/")
    payload = {"url": cand.url_normatif, "status_resmi": "valid",
               "status_duplikasi": "tidak_duplikat", "sumber": "panitia",
               "external_ref": "resmi-1"}
    rows = tilik_official.parse_import({"format": "manual", **payload})
    hasil = tilik_official.import_rows(db, settings, rows, users[1].id)
    db.commit()
    assert hasil["diimpor"] == 1
    db.refresh(rec)
    assert rec.status_verifikasi_resmi == "valid"
    assert rec.status_duplikasi_global == "tidak_duplikat"
    assert rec.official_source == "panitia"
    lagi = tilik_official.import_rows(db, settings, rows, users[1].id)
    db.commit()
    assert lagi["idempoten"] == ["resmi-1"]
    assert tilik.queue_for(rec) == "valid"
    lain, _ = _add(db, "https://impor-lain.example/")
    konflik = tilik_official.parse_import({
        "format": "manual", "url": lain.url_normatif, "status_resmi": "valid",
        "status_duplikasi": "tidak_duplikat", "sumber": "panitia",
        "external_ref": "resmi-1"})
    with pytest.raises(tilik_official.OfficialError):
        tilik_official.import_rows(db, settings, konflik, users[1].id)


def test_pemisahan_data_simulasi(env):
    settings, db, users = env
    cand, _ = _add(db, "https://simulasi.example/", simulasi=True)
    rows = tilik_official.parse_import({
        "format": "manual", "url": cand.url_normatif,
        "status_resmi": "valid", "sumber": "panitia"})
    with pytest.raises(tilik_official.OfficialError):
        tilik_official.import_rows(db, SimpleNamespace(profile="kompetisi"),
                                   rows, users[1].id)


def test_integritas_bukti_dan_cadangan(env):
    _, db, users = env
    cand, rec = _add(db, "https://cadangan.example/")
    _ready_send(db, rec, users[1])
    tilik.claim_submission(db, rec, users[1].id, profile="simulasi")
    with pytest.raises(tilik.TilikIntegrityError):
        tilik.record_submission(db, rec, users[1].id, "kunci-bukti-001", "terkirim", profile="simulasi")
    tilik.release_submission(db, rec, users[1].id)
    cand.status = "disetujui_dilaporkan"
    rec.status_investigasi = "kandidat_cadangan"
    rec.status_review = "menunggu"
    db.commit()
    with pytest.raises(tilik.TilikError):
        tilik.take_backup(db, users[1].id, profile="simulasi")
    rec.status_review = "disetujui"
    db.commit()
    with pytest.raises(tilik.TilikError):
        tilik.take_backup(db, users[1].id, profile="simulasi")
    ev = _valid_bukti(db, cand, users[0])
    cand.status = "disetujui_dilaporkan"
    db.commit()
    hasil = tilik.take_backup(db, users[1].id, profile="simulasi")
    assert hasil["candidate_id"] == cand.id
    assert hasil["status_investigasi"] == "siap_dikirim"
    db.refresh(rec)
    assert rec.status_review == "disetujui"
    assert rec.claimed_by == users[1].id
    ev.konten_text = "bukti diubah"
    db.commit()
    with pytest.raises(tilik.TilikIntegrityError):
        tilik.set_queue(db, rec, "siap_kirim", users[1].id, profile="simulasi")


def test_cadangan_melewati_duplikat_internal(env):
    _, db, users = env
    dup, rec = _add(db, "https://cadangan-dup.example/")
    _valid_bukti(db, dup, users[0])
    dup.status = "disetujui_dilaporkan"
    rec.status_investigasi = "kandidat_cadangan"
    rec.status_review = "disetujui"
    rec.status_duplikasi_internal = "duplikat_internal"
    db.commit()
    with pytest.raises(tilik.TilikError):
        tilik.take_backup(db, users[1].id, profile="simulasi")
    unik, rec2 = _add(db, "https://cadangan-unik.example/")
    _valid_bukti(db, unik, users[0])
    unik.status = "disetujui_dilaporkan"
    rec2.status_investigasi = "kandidat_cadangan"
    rec2.status_review = "disetujui"
    db.commit()
    hasil = tilik.take_backup(db, users[1].id, profile="simulasi")
    assert hasil["candidate_id"] == unik.id


def test_serialisasi_dan_antrean(env):
    _, db, users = env
    cand, rec = _add(db, "https://antrean.example/")
    hasil = tilik.set_queue(db, rec, "review_manusia", users[0].id, profile="simulasi")
    assert hasil["antrean"] == "review_manusia"
    daftar = tilik.list_records(db, antrean="review_manusia")
    assert any(row["candidate_id"] == cand.id for row in daftar["items"])
    ringkas = tilik.pantau_ringkasan(db)
    assert ringkas["total_kandidat"] >= 1
    assert ringkas["poin_resmi"] is None
    assert "Tidak ada prediksi poin" in ringkas["catatan"]

def test_integritas_gagal_mencabut_persetujuan(env):
    _, db, users = env
    cand, rec = _add(db, "https://cabut.example/")
    ev = _valid_bukti(db, cand, users[0])
    cand.status = "disetujui_dilaporkan"
    rec.status_investigasi = "disetujui"
    rec.status_review = "disetujui"
    db.commit()
    tilik.set_queue(db, rec, "siap_kirim", users[1].id, profile="simulasi")
    db.commit()
    ev.konten_text = "bukti berubah setelah persetujuan"
    db.commit()
    with pytest.raises(tilik.TilikIntegrityError):
        tilik.set_queue(db, rec, "siap_kirim", users[1].id, profile="simulasi")
    db.refresh(cand)
    from sibertrace.models import Review
    assert cand.status == "menunggu_validasi_manusia"
    assert db.scalar(select(Review.id).where(
        Review.candidate_id == cand.id,
        Review.alasan.contains("integritas"))) is not None


def test_impor_wajib_status_dan_tidak_menurunkan_status_resmi(env):
    settings, db, users = env
    cand, rec = _add(db, "https://resmi-kenal.example/")
    with pytest.raises(tilik_official.OfficialError):
        tilik_official.parse_import({"format": "manual", "url": cand.url_normatif})
    rows = tilik_official.parse_import({
        "format": "manual", "url": cand.url_normatif, "status_resmi": "valid",
        "status_duplikasi": "tidak_duplikat", "sumber": "panitia",
        "external_ref": "kenal-1"})
    tilik_official.import_rows(db, settings, rows, users[1].id)
    db.commit()
    unknown = tilik_official.parse_import({
        "format": "manual", "url": cand.url_normatif,
        "status_resmi": "belum_diketahui", "sumber": "panitia",
        "external_ref": "kenal-2"})
    hasil = tilik_official.import_rows(db, settings, unknown, users[1].id)
    db.commit()
    db.refresh(rec)
    assert hasil["diimpor"] == 1
    assert rec.status_verifikasi_resmi == "valid"
    assert rec.status_duplikasi_global == "tidak_duplikat"


def test_ringkasan_resmi_eksklusif_dan_tidak_negatif(env):
    _, db, _ = env
    _, rec = _add(db, "https://ringkas-a.example/")
    rec.status_verifikasi_resmi = "valid"
    rec.status_duplikasi_global = "duplikat"
    db.commit()
    _, rec2 = _add(db, "https://ringkas-b.example/")
    rec2.status_verifikasi_resmi = "ditolak"
    _, rec3 = _add(db, "https://ringkas-c.example/")
    rec3.status_verifikasi_resmi = "valid"
    rec3.status_duplikasi_global = "tidak_duplikat"
    db.commit()
    ringkas = tilik.pantau_ringkasan(db)
    assert ringkas["duplikat_resmi"] == 1
    assert ringkas["valid_resmi"] == 1
    assert ringkas["ditolak_resmi"] == 1
    assert ringkas["belum_diketahui_resmi"] >= 0
    assert (ringkas["valid_resmi"] + ringkas["ditolak_resmi"]
            + ringkas["duplikat_resmi"] + ringkas["belum_diketahui_resmi"]
            == ringkas["total_kandidat"])


def test_api_resmi_memaksa_url_dan_sumber(env, monkeypatch):
    settings, db, users = env
    cand, rec = _add(db, "https://api-a.example/", simulasi=False)
    other, other_rec = _add(db, "https://api-b.example/", simulasi=False)
    db.get(SystemSetting, "tilik.official_api").value = json.dumps({
        "enabled": True, "url": "https://panitia.example/check",
        "sumber": "panitia-api", "timeout_s": 5})
    db.get(SystemSetting, "izin.tilik_api").value = json.dumps({
        "allowed": True, "allowed_by": "uji", "allowed_at": "2026-01-01T00:00:00"})
    db.commit()
    monkeypatch.setattr("sibertrace.mode_lock.network_allowed",
                        lambda db, profile: True)
    dipanggil = {}

    class Respons:
        status = 200
        content = json.dumps({"result": {
            "url": other.url_normatif, "status_resmi": "valid",
            "status_duplikasi": "tidak_duplikat", "sumber": "sumber-palsu",
        }}).encode()

    def fake_fetch(url, **kwargs):
        dipanggil["url"] = url
        return Respons()

    monkeypatch.setattr("sibertrace.ssrf.fetch_isolated", fake_fetch)
    hasil = tilik_official.check_api(
        db, SimpleNamespace(profile="kompetisi"), rec, users[1].id)
    db.commit()
    db.refresh(rec)
    db.refresh(other_rec)
    assert rec.status_verifikasi_resmi == "valid"
    assert other_rec.status_verifikasi_resmi == "belum_diketahui"
    assert hasil["sumber"] == "panitia-api"
    assert "api-a.example" in dipanggil["url"]
    check = db.scalar(select(TilikOfficialCheck).where(
        TilikOfficialCheck.tilik_id == rec.id))
    assert check is not None and check.sumber == "panitia-api"
    assert check.sumber_jenis == "api"


def test_pencabutan_persetujuan_setelah_klaim_memblokir_kirim(env):
    _, db, users = env
    cand, rec = _add(db, "https://cabut-setelah-klaim.example/")
    _valid_bukti(db, cand, users[0])
    _ready_send(db, rec, users[1])
    tilik.claim_submission(db, rec, users[1].id, profile="simulasi")
    cand.status = "ditolak"
    db.commit()
    with pytest.raises(tilik.TilikConflict):
        tilik.record_submission(db, rec, users[1].id, "kunci-cabut-001",
                                "terkirim", profile="simulasi")
    db.rollback()
    db.refresh(rec)
    assert rec.status_pengiriman == "sedang_dikirim_operator"
    assert db.scalar(select(TilikSubmissionEvent.id).where(
        TilikSubmissionEvent.idempotency_key == "kunci-cabut-001")) is None


def test_cadangan_ditolak_setelah_masuk_antrean_tidak_diambil(env):
    _, db, users = env
    cand, rec = _add(db, "https://cabut-cadangan.example/")
    _valid_bukti(db, cand, users[0])
    cand.status = "disetujui_dilaporkan"
    rec.status_investigasi = "kandidat_cadangan"
    rec.status_review = "disetujui"
    db.commit()
    cand.status = "ditolak"
    db.commit()
    with pytest.raises(tilik.TilikError):
        tilik.take_backup(db, users[1].id, profile="simulasi")
    db.refresh(rec)
    assert rec.status_investigasi == "kandidat_cadangan"
    assert rec.claimed_by is None


def test_cadangan_menolak_persetujuan_yang_dicabut_saat_update(env, monkeypatch):
    _, db, users = env
    cand, rec = _add(db, "https://cabut-balapan.example/")
    _valid_bukti(db, cand, users[0])
    cand.status = "disetujui_dilaporkan"
    rec.status_investigasi = "kandidat_cadangan"
    rec.status_review = "disetujui"
    db.commit()

    def fake_verify(*args, **kwargs):
        target = db.get(Candidate, cand.id)
        target.status = "ditolak"
        return {"layak": True, "alasan": [], "checks": [], "jumlah_bukti": 1}

    monkeypatch.setattr(tilik.integritas, "verify_candidate", fake_verify)
    with pytest.raises(tilik.TilikError):
        tilik.take_backup(db, users[1].id, profile="simulasi")
    db.refresh(rec)
    assert rec.status_investigasi == "kandidat_cadangan"
    assert rec.claimed_by is None


def test_kirim_final_menolak_duplikat_yang_muncul_bersamaan(env, monkeypatch):
    settings, db, users = env
    cand, rec = _add(db, "https://toctou.example/")
    _valid_bukti(db, cand, users[0])
    _ready_send(db, rec, users[1])
    tilik.claim_submission(db, rec, users[1].id, profile="simulasi")
    other_engine = make_engine(str(settings.db_path))
    other = new_session_factory(other_engine)()
    real = tilik.integritas.verify_candidate

    def flip_then_verify(*args, **kwargs):
        other.execute(text(
            "UPDATE tilik_records SET status_duplikasi_internal='duplikat_internal' "
            "WHERE id=:id"), {"id": rec.id})
        other.commit()
        return real(*args, **kwargs)

    monkeypatch.setattr(tilik.integritas, "verify_candidate", flip_then_verify)
    try:
        with pytest.raises(tilik.TilikConflict):
            tilik.record_submission(db, rec, users[1].id, "kunci-toctou-001",
                                    "terkirim", profile="simulasi")
    finally:
        other.close()
        other_engine.dispose()
    db.rollback()
    db.refresh(rec)
    assert rec.status_pengiriman == "sedang_dikirim_operator"
    assert rec.claimed_by == users[1].id
    assert db.scalar(select(TilikSubmissionEvent.id).where(
        TilikSubmissionEvent.idempotency_key == "kunci-toctou-001")) is None


def test_impor_ref_ganda_satu_batch(env):
    settings, db, users = env
    satu, _ = _add(db, "https://batch-a.example/")
    dua, _ = _add(db, "https://batch-b.example/")
    baris = [
        {"url": satu.url_normatif, "status_resmi": "valid",
         "status_duplikasi": "tidak_duplikat", "sumber": "panitia",
         "external_ref": "batch-1"},
        {"url": dua.url_normatif, "status_resmi": "valid",
         "status_duplikasi": "tidak_duplikat", "sumber": "panitia",
         "external_ref": "batch-1"},
    ]
    rows = tilik_official.parse_import({
        "format": "json", "content": json.dumps({"results": baris})})
    with pytest.raises(tilik_official.OfficialError):
        tilik_official.import_rows(db, settings, rows, users[1].id)
    db.rollback()
    assert db.scalar(select(TilikOfficialCheck.id)) is None

    rows = tilik_official.parse_import({
        "format": "json", "content": json.dumps({"results": [baris[0], baris[0]]})})
    hasil = tilik_official.import_rows(db, settings, rows, users[1].id)
    db.commit()
    assert hasil["diimpor"] == 1
    assert hasil["idempoten"] == ["batch-1"]
    assert db.scalar(select(TilikOfficialCheck.id)) is not None


def test_impor_tanpa_status_duplikasi_tidak_menghapus_duplikat_global(env):
    settings, db, users = env
    cand, rec = _add(db, "https://tanpa-dup.example/")
    rec.status_duplikasi_global = "duplikat"
    db.commit()
    rows = tilik_official.parse_import({
        "format": "manual", "url": cand.url_normatif,
        "status_resmi": "valid", "sumber": "panitia",
        "external_ref": "tanpa-dup-1"})
    hasil = tilik_official.import_rows(db, settings, rows, users[1].id)
    db.commit()
    db.refresh(rec)
    assert hasil["diimpor"] == 1
    assert rec.status_verifikasi_resmi == "valid"
    assert rec.status_duplikasi_global == "duplikat"


def test_impor_status_pemblokiran_resmi_terpisah(env):
    settings, db, users = env
    cand, rec = _add(db, "https://status-blokir.example/")
    rows = tilik_official.parse_import({
        "format": "manual", "url": cand.url_normatif,
        "status_resmi": "ditolak", "status_duplikasi": "tidak_duplikat",
        "status_pemblokiran_resmi": "diblokir", "sumber": "panitia",
        "external_ref": "status-blokir-1"})
    result = tilik_official.import_rows(db, settings, rows, users[1].id)
    db.commit()
    db.refresh(rec)
    check = db.scalar(select(TilikOfficialCheck).where(
        TilikOfficialCheck.candidate_id == cand.id))
    db.refresh(rec)
    assert result["hasil"][0]["status_pemblokiran_resmi"] == "diblokir"
    assert check.status_verifikasi_resmi == "ditolak"
    assert check.status_duplikasi_global == "tidak_duplikat"
    assert check.status_pemblokiran_resmi == "diblokir"
    assert rec.status_pemblokiran_resmi == "diblokir"


def test_valid_resmi_tidak_membatalkan_duplikat_internal(env):
    settings, db, users = env
    cand, rec = _add(db, "https://valid-tapi-dup.example/")
    rec.status_duplikasi_internal = "duplikat_internal"
    db.commit()
    rows = tilik_official.parse_import({
        "format": "manual", "url": cand.url_normatif,
        "status_resmi": "valid", "status_duplikasi": "tidak_duplikat",
        "sumber": "panitia", "external_ref": "valid-dup-1"})
    tilik_official.import_rows(db, settings, rows, users[1].id)
    db.commit()
    db.refresh(rec)
    assert rec.status_verifikasi_resmi == "valid"
    assert tilik.queue_for(rec) == "duplikat"
    with pytest.raises(tilik.TilikConflict):
        tilik.set_queue(db, rec, "siap_kirim", users[1].id, profile="simulasi")


def test_ringkasan_siap_tidak_menghitung_yang_sudah_terkirim(env):
    _, db, users = env
    cand, rec = _add(db, "https://ringkas-siap.example/")
    _valid_bukti(db, cand, users[0])
    _ready_send(db, rec, users[1])
    assert tilik.pantau_ringkasan(db)["siap_dikirim"] == 1
    tilik.claim_submission(db, rec, users[1].id, profile="simulasi")
    tilik.record_submission(db, rec, users[1].id, "kunci-ringkas-001",
                            "terkirim", profile="simulasi")
    ringkas = tilik.pantau_ringkasan(db)
    assert ringkas["siap_dikirim"] == 0
    assert ringkas["terkirim"] == 1


def test_profil_none_tidak_dianggap_simulasi(env):
    _, db, users = env
    cand, rec = _add(db, "https://profil-none.example/")
    _valid_bukti(db, cand, users[0])
    _ready_send(db, rec, users[1])
    with pytest.raises(tilik.TilikNotAvailable):
        tilik.claim_submission(db, rec, users[1].id)
    rec.status_investigasi = "kandidat_cadangan"
    rec.status_review = "disetujui"
    db.commit()
    cand.status = "disetujui_dilaporkan"
    db.commit()
    with pytest.raises(tilik.TilikError):
        tilik.take_backup(db, users[1].id)


def test_impor_ref_bentrok_bersamaan_dianggap_idempoten(env, monkeypatch):
    settings, db, users = env
    cand, rec = _add(db, "https://ref-balapan.example/")
    other_engine = make_engine(str(settings.db_path))
    other = new_session_factory(other_engine)()
    real = tilik_official.tilik.ensure_record

    def insert_then_ensure(*args, **kwargs):
        other.add(TilikOfficialCheck(
            tilik_id=rec.id, candidate_id=cand.id, url=cand.url_normatif,
            status_verifikasi_resmi="valid", status_duplikasi_global="tidak_duplikat",
            sumber="panitia", sumber_jenis="manual", external_ref="race-1",
            diperiksa_at=utcnow()))
        other.commit()
        return real(*args, **kwargs)

    monkeypatch.setattr(tilik_official.tilik, "ensure_record", insert_then_ensure)
    rows = tilik_official.parse_import({
        "format": "manual", "url": cand.url_normatif, "status_resmi": "valid",
        "status_duplikasi": "tidak_duplikat", "sumber": "panitia",
        "external_ref": "race-1"})
    try:
        hasil = tilik_official.import_rows(db, settings, rows, users[1].id)
        db.commit()
    finally:
        other.close()
        other_engine.dispose()
    assert hasil["diimpor"] == 0
    assert hasil["idempoten"] == ["race-1"]
    assert db.scalar(select(TilikOfficialCheck.id).where(
        TilikOfficialCheck.external_ref == "race-1")) is not None


def test_kandidat_sudah_dilaporkan_tidak_bisa_dikirim_ulang(env):
    _, db, users = env
    cand, rec = _add(db, "https://sudah-dilaporkan.example/")
    _valid_bukti(db, cand, users[0])
    cand.status = "sudah_dilaporkan"
    rec.status_investigasi = "siap_dikirim"
    rec.status_review = "disetujui"
    rec.status_pengiriman = "belum_dikirim"
    db.commit()
    assert tilik.pantau_ringkasan(db)["siap_dikirim"] == 0
    assert tilik.list_records(db, antrean="siap_kirim")["total"] == 0
    assert tilik.serialize_record(db, rec)["antrean"] == "menunggu_verifikasi"
    with pytest.raises(tilik.TilikConflict):
        tilik.set_queue(db, rec, "siap_kirim", users[1].id, profile="simulasi")
    with pytest.raises(tilik.TilikConflict):
        tilik.claim_submission(db, rec, users[1].id, profile="simulasi")
    rec.status_investigasi = "kandidat_cadangan"
    db.commit()
    with pytest.raises(tilik.TilikError):
        tilik.take_backup(db, users[1].id, profile="simulasi")
    assert db.scalar(select(TilikSubmissionEvent.id)) is None


def test_kirim_dibatalkan_bila_kandidat_berubah_setelah_record_update(env):
    settings, db, users = env
    cand, rec = _add(db, "https://kandidat-berubah.example/")
    _valid_bukti(db, cand, users[0])
    _ready_send(db, rec, users[1])
    tilik.claim_submission(db, rec, users[1].id, profile="simulasi")
    other_engine = make_engine(str(settings.db_path))
    other = new_session_factory(other_engine)()
    try:
        other.execute(text(
            "CREATE TRIGGER tilik_flip_candidate "
            "AFTER UPDATE OF status_pengiriman ON tilik_records "
            "WHEN NEW.id = %d AND NEW.status_pengiriman = 'dikirim_manual' "
            "BEGIN UPDATE candidates SET status='ditolak' WHERE id=%d; END"
            % (rec.id, cand.id)))
        other.commit()
        with pytest.raises(tilik.TilikConflict):
            tilik.record_submission(db, rec, users[1].id, "kunci-berubah-001",
                                    "terkirim", profile="simulasi")
    finally:
        db.rollback()
        other.execute(text("DROP TRIGGER IF EXISTS tilik_flip_candidate"))
        other.commit()
        other.close()
        other_engine.dispose()
    db.refresh(rec)
    assert rec.status_pengiriman == "sedang_dikirim_operator"
    assert rec.claimed_by == users[1].id
    assert db.scalar(select(TilikSubmissionEvent.id).where(
        TilikSubmissionEvent.idempotency_key == "kunci-berubah-001")) is None
    db.refresh(cand)
    assert cand.status == "disetujui_dilaporkan"


def test_status_resmi_ditolak_tidak_masuk_siap_kirim(env):
    _, db, users = env
    cand, rec = _add(db, "https://resmi-ditolak.example/")
    _valid_bukti(db, cand, users[0])
    cand.status = "disetujui_dilaporkan"
    rec.status_review = "disetujui"
    rec.status_verifikasi_resmi = "ditolak"
    db.commit()
    with pytest.raises(tilik.TilikConflict):
        tilik.set_queue(db, rec, "siap_kirim", users[1].id, profile="simulasi")
    rec.status_investigasi = "siap_dikirim"
    db.commit()
    assert tilik.pantau_ringkasan(db)["siap_dikirim"] == 0

def test_kemiripan_internal_tidak_mengubah_status_kandidat(env):
    _, db, users = env
    teks = "slot gacor bonus deposit harian layanan pelanggan"
    cand, rec = _add(db, "https://status-a.example/", text=teks)
    _add(db, "https://status-b.example/", text=teks)
    before = cand.status
    hasil = tilik.check_duplicates(db, cand, user_id=users[0].id)
    db.refresh(cand)
    assert hasil["verdict"] == "kemiripan_konten"
    # Kemiripan hanya indikasi internal; status kandidat tidak menjadi ilegal.
    assert cand.status == before == "kandidat_baru"
    assert rec.status_duplikasi_internal == "kemiripan_konten"

def test_sidik_konten_rusak_tidak_membuat_pemeriksaan_gagal(env):
    _, db, users = env
    cand, rec = _add(db, "https://sidik-rusak.example/", text="teks uji")
    rec.content_fingerprint = "bukan-hex"
    db.commit()
    hasil = tilik.check_duplicates(db, cand, user_id=users[0].id)
    assert hasil["verdict"] == "unik"
    assert rec.content_fingerprint == ""
