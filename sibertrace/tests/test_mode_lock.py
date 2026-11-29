import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sibertrace import mode_lock
from sibertrace.models import SystemSetting


def future_stamp(days: int = 30) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    SystemSetting.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def put(db, key, value):
    db.merge(SystemSetting(key=key, value=json.dumps(value)))
    db.commit()


def grant(db):
    for key in ("izin.jaringan", "izin.sumber"):
        put(db, key, {"allowed": True, "allowed_by": 1,
                      "allowed_at": "2026-11-28T12:00:00",
                      "expires_at": future_stamp(),
                      "scope": ["investigasi", "kompetisi"]})


def test_investigation_does_not_require_competition_schedule(db):
    grant(db)
    assert mode_lock.can_activate(db, "investigasi", "investigasi")[0]


@pytest.mark.parametrize("stamp", ["2026-11-28", "20261128", 20261128])
def test_date_only_permission_cannot_activate(db, stamp):
    grant(db)
    put(db, "jadwal.kompetisi", {"start_submit": "2026-12-05T00:00:00",
                                "end_submit": "2026-12-06T00:00:00"})
    put(db, "izin.jaringan", {"allowed": True, "allowed_by": 1, "allowed_at": stamp})
    assert not mode_lock.can_activate(db, "investigasi", "investigasi")[0]


@pytest.mark.parametrize("kill", [None, "", "FALSE", "garbage", "true"])
def test_missing_or_invalid_kill_switch_blocks_network(db, kill):
    grant(db)
    put(db, "jadwal.kompetisi", {"start_submit": "2026-12-05T00:00:00",
                                "end_submit": "2026-12-06T00:00:00"})
    db.add(SystemSetting(key="mode", value="investigasi"))
    if kill is not None:
        db.add(SystemSetting(key="network_kill_switch", value=kill))
    db.commit()
    assert not mode_lock.network_allowed(db, "investigasi")


@pytest.mark.parametrize("schedule", [
    {"start_submit": "bad", "end_submit": "bad"},
    {"start_submit": "2026-12-06T00:00:00", "end_submit": "2026-12-05T00:00:00"},
])
def test_competition_requires_valid_ordered_schedule(db, schedule):
    grant(db)
    put(db, "verifikasi.aturan_kompetisi", {"verified": True, "verified_by": 1,
        "verified_at": "2026-11-28T12:00:00", "sumber": "fixture lokal"})
    put(db, "jadwal.kompetisi", schedule)
    assert not mode_lock.can_activate(db, "kompetisi", "kompetisi")[0]


@pytest.mark.parametrize("profile,target,expected", [
    ("simulasi", "simulasi", True), ("simulasi", "investigasi", False),
    ("simulasi", "kompetisi", False), ("investigasi", "simulasi", True),
    ("investigasi", "investigasi", True), ("investigasi", "kompetisi", False),
    ("kompetisi", "simulasi", True), ("kompetisi", "investigasi", False),
    ("kompetisi", "kompetisi", True), ("invalid", "investigasi", False),
    ("investigasi", "invalid", False),
])
def test_profile_mode_matrix(db, profile, target, expected):
    grant(db)
    put(db, "jadwal.kompetisi", {"start_submit": "2026-12-05T00:00:00+07:00",
                                "end_submit": "2026-12-06T00:00:00+07:00"})
    put(db, "verifikasi.aturan_kompetisi", {"verified": True, "verified_by": 1,
        "verified_at": "2026-11-28T12:00:00Z", "sumber": "fixture lokal"})
    assert mode_lock.can_activate(db, profile, target)[0] is expected


@pytest.mark.parametrize("key", ["izin.jaringan", "izin.sumber"])
def test_revoking_permission_immediately_locks_effective_mode(db, key):
    grant(db)
    db.add_all([SystemSetting(key="mode", value="investigasi"),
                SystemSetting(key="network_kill_switch", value="false")])
    db.commit()
    assert mode_lock.network_allowed(db, "investigasi")
    put(db, key, {"allowed": False, "allowed_by": 1,
                  "allowed_at": "2026-11-28T12:00:00"})
    assert mode_lock.effective_mode(db, "investigasi") == "simulasi"
    assert not mode_lock.network_allowed(db, "investigasi")


@pytest.mark.parametrize("key", ["izin.jaringan", "izin.sumber"])
def test_permission_requires_future_expiry(db, key):
    grant(db)
    put(db, key, {"allowed": True, "allowed_by": 1,
                  "allowed_at": "2026-11-28T12:00:00",
                  "scope": ["investigasi"], "expires_at": future_stamp()})
    assert mode_lock.can_activate(db, "investigasi", "investigasi")[0]
    put(db, key, {"allowed": True, "allowed_by": 1,
                  "allowed_at": "2026-11-28T12:00:00",
                  "scope": ["investigasi"],
                  "expires_at": future_stamp(days=-1)})
    assert not mode_lock.can_activate(db, "investigasi", "investigasi")[0]
    put(db, key, {"allowed": True, "allowed_by": 1,
                  "allowed_at": "2026-11-28T12:00:00",
                  "scope": ["investigasi"]})
    assert not mode_lock.can_activate(db, "investigasi", "investigasi")[0]


@pytest.mark.parametrize("key", ["izin.jaringan", "izin.sumber"])
def test_permission_rejects_future_authorization_time(db, key):
    grant(db)
    put(db, key, {"allowed": True, "allowed_by": 1,
                  "allowed_at": future_stamp(),
                  "scope": ["investigasi"], "expires_at": future_stamp()})
    assert not mode_lock.can_activate(db, "investigasi", "investigasi")[0]


@pytest.mark.parametrize("key", ["izin.jaringan", "izin.sumber"])
@pytest.mark.parametrize("scope", [None, [], "investigasi-lain", ["investigasi-lain"]])
def test_permission_requires_matching_scope(db, key, scope):
    grant(db)
    data = {"allowed": True, "allowed_by": 1,
            "allowed_at": "2026-11-28T12:00:00",
            "expires_at": future_stamp()}
    if scope is not None:
        data["scope"] = scope
    put(db, key, data)
    assert not mode_lock.can_activate(db, "investigasi", "investigasi")[0]


def test_permission_scope_semua_allows_both_real_modes(db):
    for key in ("izin.jaringan", "izin.sumber"):
        put(db, key, {"allowed": True, "allowed_by": 1,
                      "allowed_at": "2026-11-28T12:00:00",
                      "expires_at": future_stamp(), "scope": "semua"})
    put(db, "jadwal.kompetisi", {"start_submit": "2026-12-05T00:00:00",
                                "end_submit": "2026-12-06T00:00:00"})
    put(db, "verifikasi.aturan_kompetisi", {"verified": True, "verified_by": 1,
        "verified_at": "2026-11-28T12:00:00", "sumber": "fixture lokal"})
    assert mode_lock.can_activate(db, "investigasi", "investigasi")[0]
    assert mode_lock.can_activate(db, "kompetisi", "kompetisi")[0]
