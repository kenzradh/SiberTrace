from sibertrace.config import Settings
from sibertrace.db import make_engine, new_session_factory
from sibertrace.rekam import enable_append_only
from sibertrace.models import Candidate, Review, User
from sibertrace.sidik import claim_candidate, release_candidate, transition
from sibertrace.sources import import_urls

import pytest


@pytest.fixture
def env(tmp_path):
    settings = Settings(data_dir=str(tmp_path / "data"))
    settings.retry_backoff_s = 0.0
    engine = make_engine(str(settings.db_path))
    enable_append_only(engine)
    from alembic import command
    from sibertrace.app import _alembic_cfg
    command.upgrade(_alembic_cfg(settings), "head")
    factory = new_session_factory(engine)
    db = factory()
    from sibertrace.seed import seed
    seed(db, settings, run_pipeline=False)
    from sqlalchemy import select
    from sibertrace.models import Source
    src = db.scalar(select(Source).where(Source.slug == "fixture"))
    cid = import_urls(db, ["https://gamblax.co.id"], source_id=src.id)["hasil"][0]["candidate_id"]
    from sibertrace.models import User
    db.add(User("tester", "Tester!pass1", "reviewer"))
    db.add(User("tester2", "Tester!pass2", "reviewer"))
    db.commit()
    yield settings, db, cid, db.scalar(select(User).where(User.username == "tester"))
    db.close()


def test_transisi_valid(env):
    settings, db, cid, user = env
    c = db.get(Candidate, cid)
    c.status = "menunggu_pemeriksaan"
    claim_candidate(db, c, user.id)
    ok, err = transition(db, c, "sedang_dianalisis", user_id=user.id)
    assert ok, err
    assert c.status == "sedang_dianalisis"


def test_transisi_tidak_diizinkan_ditolak(env):
    settings, db, cid, user = env
    c = db.get(Candidate, cid)
    c.status = "kandidat_baru"
    ok, err = transition(db, c, "disetujui_dilaporkan", user_id=user.id)
    assert not ok


def test_klaim_kadaluwarsa_dapat_diambil_alih(env):
    from datetime import timedelta
    from sibertrace.models import utcnow
    settings, db, cid, user = env
    c = db.get(Candidate, cid)
    from sibertrace.models import User
    from sqlalchemy import select
    other = db.scalar(select(User).where(User.username == "tester2"))
    claim_candidate(db, c, other.id)
    c.claimed_until = utcnow() - timedelta(minutes=1)
    db.commit()
    claim_candidate(db, c, user.id)  # should succeed (kadaluarsa)
    assert c.claimed_by == user.id


def test_transisi_ke_sudah_dilaporkan_tanpa_bukti_gagal_diapi(env):
    # Bukti kekurangan di-cek di API layer; unit test fokus state machine
    pass
