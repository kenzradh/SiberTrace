"""ST-001: penguncian mode fail-closed.

Mode nyata (investigasi/kompetisi) hanya aktif jika SELURUH persyaratan
terstruktur terpenuhi, tercatat, dan dapat diaudit. Tidak ada pengecekan
berbasis kata di dalam string konfigurasi.

Persyaratan dipisah:
- `izin.sumber`       : izin memakai sumber data (JSON terstruktur)
- `izin.jaringan`     : izin akses jaringan nyata (JSON terstruktur)
- `verifikasi.aturan_kompetisi` : verifikasi aturan kompetisi (JSON terstruktur)
- `jadwal.kompetisi`  : konfigurasi jadwal saja (BUKAN bukti verifikasi)
"""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from .models import SystemSetting

REAL_MODES = ("investigasi", "kompetisi")
ALL_MODES = ("simulasi", "investigasi", "kompetisi")

# Mode yang boleh diaktifkan untuk tiap profil data.
PROFILE_MODES = {
    "simulasi": {"simulasi"},
    "investigasi": {"simulasi", "investigasi"},
    "kompetisi": {"simulasi", "kompetisi"},
}


def _load_json(db: Session, key: str) -> dict:
    row = db.get(SystemSetting, key)
    if row is None or not row.value:
        return {}
    try:
        data = json.loads(row.value)
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _flag(data: dict, field: str = "allowed") -> bool:
    return data.get(field) is True


def _timestamp(raw) -> datetime | None:
    if not isinstance(raw, str) or len(raw) < 19 or raw[10] != "T":
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _ts_ok(data: dict) -> bool:
    return _timestamp(data.get("allowed_at") or data.get("verified_at")) is not None


def _schedule_ok(data: dict) -> bool:
    start = _timestamp(data.get("start_submit"))
    end = _timestamp(data.get("end_submit"))
    if start is None or end is None:
        return False
    try:
        return start < end
    except TypeError:  # campuran timestamp dengan/tanpa zona tidak dibandingkan.
        return False


def requirements(db: Session, target: str) -> dict:
    """Status persyaratan terstruktur untuk target mode (fail-closed)."""
    network = _load_json(db, "izin.jaringan")
    sumber = _load_json(db, "izin.sumber")
    aturan = _load_json(db, "verifikasi.aturan_kompetisi")
    jadwal = _load_json(db, "jadwal.kompetisi")

    checks = {
        "izin_jaringan": _flag(network) and _ts_ok(network) and bool(network.get("allowed_by")),
        "izin_sumber": _flag(sumber) and _ts_ok(sumber) and bool(sumber.get("allowed_by")),
    }
    if target == "kompetisi":
        checks["jadwal_terbaca"] = _schedule_ok(jadwal)
        checks["verifikasi_aturan"] = (_flag(aturan, "verified") and _ts_ok(aturan)
                                       and bool(aturan.get("verified_by"))
                                       and bool(aturan.get("sumber")))
    return checks


def allowed_modes(db: Session, profile: str) -> set[str]:
    profile = profile if profile in PROFILE_MODES else "simulasi"
    return set(PROFILE_MODES[profile])


def can_activate(db: Session, profile: str, target: str) -> tuple[bool, dict]:
    """Kembalikan (boleh, rincian). Simulasi selalu boleh bila profil cocok."""
    profile = profile if profile in PROFILE_MODES else "simulasi"
    if target not in ALL_MODES:
        return False, {"alasan": "mode tidak dikenal", "checks": {}}
    if target not in PROFILE_MODES[profile]:
        return False, {"alasan": f"profil data '{profile}' tidak mengizinkan mode '{target}'",
                       "checks": {}}
    if target == "simulasi":
        return True, {"checks": {}}
    checks = requirements(db, target)
    ok = all(checks.values())
    return ok, {"checks": checks,
                "alasan": None if ok else "persyaratan belum lengkap"}


def effective_mode(db: Session, profile: str) -> str:
    """Mode operasional efektif. Fail-closed: mode nyata tanpa syarat -> simulasi."""
    row = db.get(SystemSetting, "mode")
    mode = row.value if row else "simulasi"
    if mode not in ALL_MODES:
        return "simulasi"
    ok, _ = can_activate(db, profile, mode)
    return mode if ok else "simulasi"


def network_allowed(db: Session, profile: str) -> bool:
    if effective_mode(db, profile) not in REAL_MODES:
        return False
    kill = db.get(SystemSetting, "network_kill_switch")
    if kill is None or kill.value != "false":
        return False
    return _flag(_load_json(db, "izin.jaringan"))
