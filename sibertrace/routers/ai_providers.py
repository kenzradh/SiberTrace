"""Router katalog penyedia AI (Nalar). Business logic ada di ai_providers."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import ai_providers
from ..ai_secrets import SecretStore, SecretStoreError
from ..deps import get_db
from ..models import AIModel, AIProvider, SystemSetting, User, utcnow
from ..rekam import audit
from ..security import require_perm

router = APIRouter(prefix="/api/nalar")

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
_KINDS = {"openai", "lokal", "offline"}


def _provider(db: Session, provider_id: int) -> AIProvider:
    row = db.get(AIProvider, provider_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(404, "provider tidak ditemukan")
    return row


def _int_field(payload: dict, key: str, default: int, lo: int, hi: int) -> int:
    raw = payload.get(key, default)
    if type(raw) is not int or not lo <= raw <= hi:
        raise HTTPException(400, f"{key} harus bilangan bulat {lo}..{hi}")
    return raw


def _float_field(payload: dict, key: str, default: float, lo: float, hi: float) -> float:
    raw = payload.get(key, default)
    if type(raw) not in (int, float) or not lo <= raw <= hi:
        raise HTTPException(400, f"{key} harus angka {lo}..{hi}")
    return float(raw)


@router.get("/providers")
def list_providers(db: Session = Depends(get_db),
                   user: User = Depends(require_perm("settings:read"))):
    rows = db.scalars(select(AIProvider).where(AIProvider.deleted_at.is_(None))
                      .order_by(AIProvider.id)).all()
    default_provider = db.get(SystemSetting, "ai.provider")
    default_model = db.get(SystemSetting, "ai.model")
    default_slug = default_provider.value if default_provider else ""
    default_model_id = default_model.value if default_model else ""
    ids = [r.id for r in rows]
    counts = {}
    if ids:
        for model in db.scalars(select(AIModel).where(AIModel.provider_id.in_(ids))).all():
            counts[model.provider_id] = counts.get(model.provider_id, 0) + 1
    return {"providers": [dict(ai_providers.provider_public(r),
                               jumlah_model=counts.get(r.id, 0),
                               default=(r.slug == default_slug)) for r in rows],
            "egress_test": bool((db.get(SystemSetting, ai_providers.ALLOWED_EGRESS) or
                                 SystemSetting(value="false")).value == "true")}


@router.post("/providers")
def create_provider(payload: dict, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("settings:write"))):
    nama = str(payload.get("nama", "")).strip()[:64]
    if not nama:
        raise HTTPException(400, "nama provider wajib diisi")
    slug = str(payload.get("slug", "")).strip().lower() or re.sub(
        r"[^a-z0-9]+", "-", nama.lower()).strip("-")[:32]
    if not _SLUG.match(slug):
        raise HTTPException(400, "slug harus 2-32 karakter [a-z0-9-]")
    koneksi = str(payload.get("koneksi", "openai"))
    if koneksi not in _KINDS:
        raise HTTPException(400, "koneksi harus openai, lokal, atau offline")
    if koneksi == "offline" and payload.get("endpoint"):
        raise HTTPException(400, "provider offline tidak memakai Base URL")
    endpoint = ""
    if koneksi != "offline":
        try:
            endpoint = ai_providers.validate_base_url(
                str(payload.get("endpoint", "")),
                allow_loopback=koneksi == "lokal")
        except ai_providers.ProviderConfigError as e:
            raise HTTPException(400, str(e)) from e
    auth_mode = str(payload.get("auth_mode", "bearer"))
    if auth_mode not in {"bearer", "none", "env"}:
        raise HTTPException(400, "auth_mode harus bearer, none, atau env")
    key = str(payload.get("api_key", "") or "")
    env = str(payload.get("api_key_env", "") or "").strip()
    if auth_mode == "env" and not env:
        raise HTTPException(400, "api_key_env wajib untuk auth_mode env")
    if auth_mode == "bearer" and koneksi != "offline" and not key and not env:
        raise HTTPException(400, "API key wajib untuk provider jaringan")
    row = AIProvider(
        slug=slug, nama=nama, koneksi=koneksi,
        tipe="lokal" if koneksi == "lokal" else ("offline" if koneksi == "offline" else "api"),
        endpoint=endpoint, model=str(payload.get("model", ""))[:64],
        auth_mode=auth_mode, api_key_env=env, enabled=payload.get("enabled") is True,
        catatan=str(payload.get("catatan", ""))[:500],
        timeout_s=_float_field(payload, "timeout_s", 30.0, 1.0, 600.0),
        max_concurrency=_int_field(payload, "max_concurrency", 2, 1, 16),
        max_input_tokens=_int_field(payload, "max_input_tokens", 4000, 1, 200000),
        max_output_tokens=_int_field(payload, "max_output_tokens", 256, 1, 65536),
        budget_daily_tokens=_int_field(payload, "budget_daily_tokens", 200000, 0, 1_000_000_000),
        budget_monthly_tokens=_int_field(payload, "budget_monthly_tokens", 0, 0, 1_000_000_000),
    )
    if key:
        if auth_mode != "bearer":
            raise HTTPException(400, "api_key hanya untuk auth_mode bearer")
        try:
            row.api_key_enc = SecretStore(request.app.state.settings.data_dir).encrypt(key)
        except SecretStoreError as e:
            raise HTTPException(400, str(e)) from e
        row.key_fingerprint = SecretStore.fingerprint(key)
    if env:
        row.api_key_env = env
        row.key_fingerprint = "env:" + env
    db.add(row)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(409, "slug provider sudah dipakai") from e
    audit(db, "nalar", "provider_dibuat", subjek=slug,
          detail={"koneksi": koneksi, "endpoint": endpoint}, user_id=user.id)
    db.commit()
    return ai_providers.provider_public(row)


@router.post("/providers/{provider_id}")
def update_provider(provider_id: int, payload: dict, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("settings:write"))):
    row = _provider(db, provider_id)
    if "nama" in payload:
        nama = str(payload["nama"]).strip()[:64]
        if not nama:
            raise HTTPException(400, "nama provider wajib diisi")
        row.nama = nama
    if "endpoint" in payload:
        try:
            row.endpoint = ai_providers.validate_base_url(
                str(payload["endpoint"]), allow_loopback=row.koneksi == "lokal")
        except ai_providers.ProviderConfigError as e:
            raise HTTPException(400, str(e)) from e
    if "model" in payload:
        row.model = str(payload["model"])[:64]
    if "catatan" in payload:
        row.catatan = str(payload["catatan"])[:500]
    if "enabled" in payload:
        row.enabled = payload["enabled"] is True
    if "timeout_s" in payload:
        row.timeout_s = _float_field(payload, "timeout_s", row.timeout_s, 1.0, 600.0)
    if "max_concurrency" in payload:
        row.max_concurrency = _int_field(payload, "max_concurrency", row.max_concurrency, 1, 16)
    if "max_input_tokens" in payload:
        row.max_input_tokens = _int_field(payload, "max_input_tokens",
                                          row.max_input_tokens, 1, 200000)
    if "max_output_tokens" in payload:
        row.max_output_tokens = _int_field(payload, "max_output_tokens",
                                           row.max_output_tokens, 1, 65536)
    if "budget_daily_tokens" in payload:
        row.budget_daily_tokens = _int_field(payload, "budget_daily_tokens",
                                             row.budget_daily_tokens, 0, 1_000_000_000)
    if "budget_monthly_tokens" in payload:
        row.budget_monthly_tokens = _int_field(payload, "budget_monthly_tokens",
                                               row.budget_monthly_tokens, 0, 1_000_000_000)
    audit(db, "nalar", "provider_diubah", subjek=row.slug,
          detail={"enabled": row.enabled}, user_id=user.id)
    db.commit()
    return ai_providers.provider_public(row)


@router.post("/providers/{provider_id}/key")
def change_key(provider_id: int, payload: dict, request: Request,
               db: Session = Depends(get_db),
               user: User = Depends(require_perm("settings:write"))):
    row = _provider(db, provider_id)
    env = str(payload.get("api_key_env", "") or "").strip()
    key = str(payload.get("api_key", "") or "")
    if payload.get("clear") is True:
        row.api_key_enc, row.api_key_env, row.key_fingerprint = "", "", ""
    elif env:
        row.api_key_env, row.api_key_enc = env, ""
        row.key_fingerprint = "env:" + env
    elif key:
        try:
            row.api_key_enc = SecretStore(request.app.state.settings.data_dir).encrypt(key)
        except SecretStoreError as e:
            raise HTTPException(500, str(e)) from e
        row.api_key_env = ""
        row.key_fingerprint = SecretStore.fingerprint(key)
    else:
        raise HTTPException(400, "isi api_key, api_key_env, atau clear=true")
    audit(db, "nalar", "provider_key_diubah", subjek=row.slug,
          detail={"fingerprint": row.key_fingerprint}, user_id=user.id)
    db.commit()
    return {"id": row.id, "has_key": bool(row.api_key_enc or row.api_key_env),
            "key_fingerprint": row.key_fingerprint}


@router.delete("/providers/{provider_id}")
def delete_provider(provider_id: int, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("settings:write"))):
    row = _provider(db, provider_id)
    row.enabled = False
    row.deleted_at = utcnow()
    row.api_key_enc = ""
    current = db.get(SystemSetting, "ai.provider")
    if current and current.value == row.slug:
        current.value = "none"
        model = db.get(SystemSetting, "ai.model")
        if model:
            model.value = ""
    audit(db, "nalar", "provider_dihapus", subjek=row.slug, user_id=user.id)
    db.commit()
    return {"id": row.id, "dihapus": True}


@router.post("/providers/{provider_id}/test")
def test_provider(provider_id: int, request: Request, payload: dict | None = None,
                  db: Session = Depends(get_db),
                  user: User = Depends(require_perm("settings:write"))):
    row = _provider(db, provider_id)
    if payload and payload.get("allow_network") is True and not row.enabled:
        raise HTTPException(400, "aktifkan provider sebelum uji jaringan")
    result = ai_providers.test_and_record(db, request.app.state.settings, row)
    audit(db, "nalar", "provider_diuji", subjek=row.slug,
          detail={"status": result.get("status"), "mode": result.get("mode")},
          user_id=user.id)
    db.commit()
    return result


@router.post("/providers/{provider_id}/discover")
def discover_models(provider_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("settings:write"))):
    row = _provider(db, provider_id)
    try:
        models, mode = ai_providers.discover(db, request.app.state.settings, row)
    except (ai_providers.ProviderConfigError, ai_providers.ProviderFetchError) as e:
        audit(db, "nalar", "provider_discovery_gagal", subjek=row.slug,
              detail={"status": getattr(e, "status", 0)}, user_id=user.id)
        db.commit()
        raise HTTPException(502, str(e)[:200]) from e
    if not models:
        raise HTTPException(404, "katalog provider kosong")
    ringkasan = ai_providers.upsert_models(db, row, models)
    audit(db, "nalar", "provider_discovery", subjek=row.slug,
          detail={"mode": mode, **ringkasan}, user_id=user.id)
    db.commit()
    return {"mode": mode, "disinkronkan_at": utcnow().isoformat(), **ringkasan}


@router.get("/providers/{provider_id}/models")
def list_models(provider_id: int, q: str = "", page: int = 1, per_page: int = 50,
                db: Session = Depends(get_db),
                user: User = Depends(require_perm("settings:read"))):
    provider = _provider(db, provider_id)
    default_provider = db.get(SystemSetting, "ai.provider")
    default_model = db.get(SystemSetting, "ai.model")
    is_default_provider = bool(default_provider and default_provider.value == provider.slug)
    default_model_id = (default_model.value if default_model else "") or ""
    page = max(1, page)
    query = select(AIModel).where(AIModel.provider_id == provider_id)
    if q.strip():
        query = query.where(AIModel.model_id.contains(q.strip()[:128]))
    rows = db.scalars(query.order_by(AIModel.model_id).offset((page - 1) * per_page)
                      .limit(per_page)).all()
    count_query = db.query(AIModel).filter(AIModel.provider_id == provider_id)
    if q.strip():
        count_query = count_query.filter(AIModel.model_id.contains(q.strip()[:128]))
    total = count_query.count()
    synced = db.scalar(select(func.max(AIModel.synced_at))
                       .where(AIModel.provider_id == provider_id))
    items = [dict(ai_providers.model_public(r),
                  default=is_default_provider and r.model_id == default_model_id)
             for r in rows]
    return {"items": items,
            "total": total, "page": page, "per_page": per_page,
            "disinkronkan_at": synced.isoformat() if synced else None}


@router.post("/providers/{provider_id}/models")
def add_manual_model(provider_id: int, payload: dict, db: Session = Depends(get_db),
                     user: User = Depends(require_perm("settings:write"))):
    row = _provider(db, provider_id)
    model_id = str(payload.get("model_id", "")).strip()[:128]
    if not model_id:
        raise HTTPException(400, "model_id wajib diisi")
    caps = payload.get("capabilities")
    if caps is not None and not isinstance(caps, dict):
        raise HTTPException(400, "capabilities harus objek")
    item = ai_providers.CatalogModel(
        model_id=model_id,
        display_name=str(payload.get("display_name", ""))[:128],
        capabilities=caps or {},
        context_window=payload.get("context_window") if type(payload.get("context_window")) is int else None,
        input_price=payload.get("input_price") if type(payload.get("input_price")) in (int, float) else None,
        output_price=payload.get("output_price") if type(payload.get("output_price")) in (int, float) else None,
    )
    ai_providers.upsert_models(db, row, [item], source="manual")
    audit(db, "nalar", "model_manual_ditambah", subjek=f"{row.slug}:{model_id}",
          user_id=user.id)
    db.commit()
    saved = db.scalar(select(AIModel).where(AIModel.provider_id == row.id,
                                            AIModel.model_id == model_id))
    return ai_providers.model_public(saved)


@router.post("/providers/{provider_id}/default")
def set_default(provider_id: int, payload: dict, db: Session = Depends(get_db),
                user: User = Depends(require_perm("settings:write"))):
    row = _provider(db, provider_id)
    model_id = str(payload.get("model_id", "")).strip()[:128]
    model = db.scalar(select(AIModel).where(AIModel.provider_id == row.id,
                                            AIModel.model_id == model_id))
    if model is None:
        raise HTTPException(404, "model tidak ada pada provider ini")
    if not model.available:
        raise HTTPException(400, "model ditandai tidak tersedia")
    row.enabled = True
    row.model = model_id
    for key, value in (("ai.provider", row.slug), ("ai.model", model_id)):
        setting = db.get(SystemSetting, key)
        if setting is None:
            db.add(SystemSetting(key=key, value=value, updated_by=user.id))
        else:
            setting.value = value
            setting.updated_by = user.id
    audit(db, "nalar", "model_default_diubah", subjek=f"{row.slug}:{model_id}",
          user_id=user.id)
    db.commit()
    return {"provider": row.slug, "model_id": model_id}


@router.get("/routes")
def list_routes(db: Session = Depends(get_db),
                user: User = Depends(require_perm("settings:read"))):
    rows = {p.slug: p for p in db.scalars(select(AIProvider).where(
        AIProvider.deleted_at.is_(None))).all()}
    tasks = []
    for task in ai_providers.AI_TASKS:
        route = ai_providers.route_public(db, task)
        target_rows = []
        for target in ai_providers.resolve_targets(db, task):
            row = rows.get(target["slug"])
            target_rows.append(dict(target, ada=row is not None,
                                    enabled=bool(row and row.enabled),
                                    last_test_status=row.last_test_status if row else "tidak_ada"))
        tasks.append(dict(route, targets=target_rows))
    return {"tasks": tasks, "catatan": "Routing hanya menyimpan slug/model; API key tetap terpisah."}


@router.post("/routes")
def set_route(payload: dict, db: Session = Depends(get_db),
              user: User = Depends(require_perm("settings:write"))):
    try:
        saved = ai_providers.save_route(db, payload, user_id=user.id)
    except ai_providers.ProviderConfigError as e:
        db.rollback()
        raise HTTPException(400, str(e)) from e
    audit(db, "nalar", "rute_tugas_diubah", subjek=saved["task"],
          detail=saved, user_id=user.id)
    db.commit()
    return saved


@router.post("/playground")
def playground(payload: dict, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_perm("settings:write"))):
    title = str(payload.get("title", "") or "")[:500]
    text = str(payload.get("text", "") or "")[:request.app.state.settings.ai_max_chars]
    if not text.strip():
        raise HTTPException(400, "text wajib diisi")
    try:
        adapter, label = ai_providers.preview_provider(
            db, request.app.state.settings, str(payload.get("provider_slug", "") or ""),
            str(payload.get("model_id", "") or ""))
    except ai_providers.ProviderConfigError as e:
        raise HTTPException(400, str(e)) from e
    result = adapter.classify(title, text,
                              max_chars=request.app.state.settings.ai_max_chars)
    audit(db, "nalar", "playground", subjek=label,
          detail={"status": result.status, "model": result.model}, user_id=user.id)
    db.commit()
    return {"provider": label, "sintetis": True, "hasil": result.as_dict()}


@router.post("/bandingkan")
def compare(payload: dict, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_perm("settings:write"))):
    title = str(payload.get("title", "") or "")[:500]
    text = str(payload.get("text", "") or "")[:request.app.state.settings.ai_max_chars]
    if not text.strip():
        raise HTTPException(400, "text wajib diisi")
    targets = payload.get("targets")
    if not isinstance(targets, list) or not 1 <= len(targets) <= 5:
        raise HTTPException(400, "targets harus daftar 1..5")
    hasil = []
    for target in targets:
        if not isinstance(target, dict):
            raise HTTPException(400, "setiap target harus objek")
        slug = str(target.get("provider_slug", "") or "")
        model_id = str(target.get("model_id", "") or "")
        try:
            adapter, label = ai_providers.preview_provider(
                db, request.app.state.settings, slug, model_id)
        except ai_providers.ProviderConfigError as e:
            hasil.append({"provider": slug or "echo", "model": model_id,
                          "status": "diblokir", "alasan": str(e)[:200]})
            continue
        hasil.append(dict(adapter.classify(
            title, text, max_chars=request.app.state.settings.ai_max_chars).as_dict(),
            provider=label))
    audit(db, "nalar", "bandingkan_model", subjek="playground",
          detail={"targets": len(targets)}, user_id=user.id)
    db.commit()
    return {"sintetis": True, "hasil": hasil}


@router.post("/egress-test")
def set_egress_test(payload: dict, db: Session = Depends(get_db),
                    user: User = Depends(require_perm("settings:write"))):
    allow = payload.get("allow") is True
    row = db.get(SystemSetting, ai_providers.ALLOWED_EGRESS)
    if row is None:
        db.add(SystemSetting(key=ai_providers.ALLOWED_EGRESS,
                             value="true" if allow else "false", updated_by=user.id))
    else:
        row.value = "true" if allow else "false"
        row.updated_by = user.id
    audit(db, "nalar", "egress_test_diubah", detail={"allow": allow}, user_id=user.id)
    db.commit()
    return {"allow": allow}


@router.get("/pemakaian")
def pemakaian(days: int = 30, db: Session = Depends(get_db),
              user: User = Depends(require_perm("settings:read"))):
    return ai_providers.usage_summary(db, days=max(1, min(365, days)))
