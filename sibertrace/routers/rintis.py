"""Router Rintis: penemuan domain, provenance, checkpoint, riwayat."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import rintis
from ..deps import get_db
from ..models import Source, SystemSetting, User, utcnow
from ..rekam import audit
from ..security import require_perm

router = APIRouter(prefix="/api/rintis")

def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, rintis.SourceLocked):
        return HTTPException(403, str(exc))
    if isinstance(exc, rintis.RintisConflict):
        return HTTPException(409, str(exc))
    return HTTPException(400, str(exc))

@router.get("/ringkasan")
def ringkasan(db: Session = Depends(get_db),
              user: User = Depends(require_perm("rintis:read"))):
    return rintis.summary(db)

@router.get("/adapters")
def adapters(db: Session = Depends(get_db),
             user: User = Depends(require_perm("rintis:read"))):
    return {"adapters": [{
        "slug": info.slug, "nama": info.nama, "jenis": info.jenis,
        "verified": info.verified, "license": info.license,
        "catatan": info.catatan, "izin": rintis.permission_for(db, info.slug),
    } for info in rintis.ADAPTER_INFO.values()]}

@router.get("/domains")
def domains(q: str = "", status: str | None = None, page: int = 1,
            per_page: int = 50, db: Session = Depends(get_db),
            user: User = Depends(require_perm("rintis:read"))):
    return rintis.list_domains(db, page=page, per_page=per_page, q=q, status=status)

@router.get("/runs")
def runs(request: Request, page: int = 1, per_page: int = 25, db: Session = Depends(get_db),
         user: User = Depends(require_perm("rintis:read"))):
    return rintis.list_runs(db, page=page, per_page=per_page,
                            settings=request.app.state.settings)

@router.get("/riwayat")
def riwayat(domain_id: int | None = None, run_id: int | None = None,
            page: int = 1, per_page: int = 50, db: Session = Depends(get_db),
            user: User = Depends(require_perm("rintis:read"))):
    return rintis.history(db, domain_id=domain_id, run_id=run_id,
                          page=page, per_page=per_page)

@router.post("/run")
def run(payload: dict, request: Request, db: Session = Depends(get_db),
        user: User = Depends(require_perm("rintis:write"))):
    adapter = str(payload.get("adapter", "fixture_domain"))[:32]
    params = payload.get("params") or {}
    if not isinstance(params, dict):
        raise HTTPException(400, "params harus objek")
    resume = payload.get("resume_run_id")
    if resume is not None and (type(resume) is not int or resume <= 0):
        raise HTTPException(400, "resume_run_id tidak valid")
    try:
        hasil = rintis.start_run(db, request.app.state.settings, adapter,
                                 params=params, user_id=user.id,
                                 queue=payload.get("queue") is not False,
                                 resume_run_id=resume)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc
    db.commit()
    return hasil

@router.post("/runs/{run_id}/jeda")
def jeda(run_id: int, db: Session = Depends(get_db),
         user: User = Depends(require_perm("rintis:write"))):
    try:
        return rintis.pause_run(db, run_id, user_id=user.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise _error(exc) from exc

@router.post("/sumber/{slug}/izin")
def izin(slug: str, payload: dict, db: Session = Depends(get_db),
         user: User = Depends(require_perm("settings:write"))):
    if slug not in rintis.ADAPTER_INFO:
        raise HTTPException(404, "adapter tidak dikenal")
    allowed = payload.get("allowed") is True
    verified = payload.get("verified") is True
    license_text = str(payload.get("license", ""))[:256]
    if allowed and (not verified or not license_text.strip()):
        raise HTTPException(400, "izin sumber publik butuh verifikasi dan lisensi")
    row = db.get(SystemSetting, "rintis.sumber")
    data = {}
    if row is not None:
        try:
            data = json.loads(row.value or "{}")
        except (TypeError, ValueError):
            data = {}
    data[slug] = {"allowed": allowed, "verified": verified,
                  "license": license_text,
                  "catatan": str(payload.get("catatan", ""))[:500]}
    if row is None:
        db.add(SystemSetting(key="rintis.sumber",
                             value=json.dumps(data, ensure_ascii=False),
                             updated_by=user.id))
    else:
        row.value = json.dumps(data, ensure_ascii=False)
        row.updated_by = user.id
    source_slug = "rintis_fixture" if slug == "fixture_domain" else "rintis_public"
    source = db.scalar(select(Source).where(Source.slug == source_slug))
    if source is None:
        source = Source(slug=source_slug, nama=rintis.ADAPTER_INFO[slug].nama,
                        jenis=rintis.ADAPTER_INFO[slug].jenis,
                        kuota_harian=500)
        db.add(source)
    source.enabled = allowed
    if allowed:
        source.tanggal_periksa_ketentuan = utcnow()
        source.ketentuan = (license_text or source.ketentuan
                            or rintis.ADAPTER_INFO[slug].license)[:2000]
    audit(db, "rintis", "izin_sumber", subjek=slug,
          detail={"allowed": allowed, "verified": verified,
                  "source_slug": source_slug, "enabled": source.enabled},
          user_id=user.id)
    db.commit()
    return {"slug": slug, "izin": data[slug],
            "sumber": {"slug": source_slug, "enabled": source.enabled}}
