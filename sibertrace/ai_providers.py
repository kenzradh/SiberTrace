"""Katalog dan koneksi penyedia AI (Nalar).

Satu adapter OpenAI-compatible dipakai untuk provider API/gateway yang
kompatibel. Semua akses jaringan melewati kebijakan egress khusus provider,
terpisah dari SSRF crawler, dan hanya aktif jika admin mengizinkan uji jaringan.
"""
from __future__ import annotations

import ipaddress
import http.client
import json
import socket
import ssl
import time
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

from .ai_secrets import SecretStore, SecretStoreError
from .config import Settings
from .models import AIModel, AIProvider, utcnow
from .ssrf import is_public_ip

ALLOWED_EGRESS = "ai.egress_test"
AI_ROUTES_KEY = "ai.routes"
AI_TASKS = ("klasifikasi", "ringkasan", "vision", "embedding")
CATALOG_LIMIT_BYTES = 1_048_576
MAX_IMPORT_MODELS = 500
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class ProviderConfigError(ValueError):
    pass


class ProviderFetchError(RuntimeError):
    def __init__(self, status: int, pesan: str):
        super().__init__(pesan)
        self.status = status


@dataclass(frozen=True)
class EgressTarget:
    base: str
    host: str
    port: int
    ips: tuple[str, ...]


@dataclass
class CatalogModel:
    model_id: str
    display_name: str = ""
    capabilities: dict | None = None
    context_window: int | None = None
    input_price: float | None = None
    output_price: float | None = None


def catalog_url(base: str) -> str:
    """GET /models relatif ke Base URL; /v1 tidak pernah digandakan."""
    base = (base or "").strip().rstrip("/")
    if not base:
        raise ProviderConfigError("Base URL wajib diisi")
    if base.endswith("/models"):
        raise ProviderConfigError("Base URL tidak boleh berakhiran /models")
    return base + "/models"


def validate_base_url(base: str, *, allow_loopback: bool) -> str:
    """Validasi struktural saat menyimpan konfigurasi (tanpa DNS)."""
    base = (base or "").strip().rstrip("/")
    if not base:
        raise ProviderConfigError("Base URL wajib diisi")
    try:
        url = urlsplit(base)
        port = url.port
    except ValueError as e:
        raise ProviderConfigError("Base URL tidak valid") from e
    if url.username or url.password or "@" in url.netloc:
        raise ProviderConfigError("Base URL tidak boleh memuat userinfo")
    if url.query or url.fragment:
        raise ProviderConfigError("Base URL tidak boleh memuat query/fragmen")
    if not url.hostname:
        raise ProviderConfigError("Base URL tanpa host")
    if url.scheme == "https":
        return base
    if url.scheme == "http" and allow_loopback and url.hostname in LOOPBACK:
        if port is not None and not 1 <= port <= 65535:
            raise ProviderConfigError("Port Base URL tidak valid")
        return base
    raise ProviderConfigError("Base URL remote wajib HTTPS; HTTP hanya untuk loopback yang disetujui")


def egress_target(base: str, *, allow_loopback: bool) -> EgressTarget:
    """Validasi DNS sekali dan simpan IP yang akan dipakai saat koneksi."""
    base = validate_base_url(base, allow_loopback=allow_loopback)
    url = urlsplit(base)
    host = url.hostname or ""
    port = url.port or (443 if url.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as e:
        raise ProviderFetchError(0, f"DNS provider gagal: {host}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_loopback:
            if allow_loopback and host in LOOPBACK:
                continue
            raise ProviderFetchError(0, "tujuan loopback tidak diizinkan")
        ok, alasan = is_public_ip(ip)
        if not ok:
            raise ProviderFetchError(0, f"tujuan provider ditolak: {alasan}")
    if not infos:
        raise ProviderFetchError(0, "DNS provider tidak menghasilkan alamat")
    return EgressTarget(base, host, port,
                        tuple(dict.fromkeys(info[4][0] for info in infos)))


def egress_guard(base: str, *, allow_loopback: bool) -> str:
    return egress_target(base, allow_loopback=allow_loopback).base


def _map_http_error(status: int) -> str:
    return {
        401: "autentikasi provider ditolak (401)",
        403: "akses provider ditolak (403)",
        404: "endpoint katalog tidak ditemukan (404)",
        429: "provider membatasi permintaan (429)",
    }.get(status, f"provider mengembalikan status {status}")


def _request_json(url: str, *, headers: dict, timeout: float,
                  target: EgressTarget):
    parsed = urlsplit(url)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if (parsed.scheme not in ("http", "https") or parsed.hostname != target.host
            or parsed.scheme != urlsplit(target.base).scheme or port != target.port):
        raise ProviderFetchError(0, "URL tidak cocok dengan target provider")
    ip = target.ips[0]
    address = ipaddress.ip_address(ip)
    if parsed.scheme == "https":
        class PinnedHTTPSConnection(http.client.HTTPSConnection):
            def connect(self):
                sock = socket.create_connection((ip, target.port), self.timeout)
                self.sock = self._context.wrap_socket(sock, server_hostname=target.host)
        conn = PinnedHTTPSConnection(target.host, target.port, timeout=timeout,
                                     context=ssl.create_default_context())
    elif address.is_loopback and parsed.hostname in LOOPBACK:
        conn = http.client.HTTPConnection(ip, target.port, timeout=timeout)
    else:
        raise ProviderFetchError(0, "HTTP hanya diizinkan untuk loopback")
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    request_headers = {**headers, "Host": parsed.netloc}
    try:
        conn.request("GET", path, headers=request_headers)
        resp = conn.getresponse()
        if 300 <= resp.status < 400:
            raise ProviderFetchError(resp.status, "redirect provider tidak diizinkan")
        if resp.status >= 400:
            raise ProviderFetchError(resp.status, _map_http_error(resp.status))
        body = resp.read(CATALOG_LIMIT_BYTES + 1)
        if len(body) > CATALOG_LIMIT_BYTES:
            raise ProviderFetchError(0, "respons katalog melebihi batas ukuran")
        chunks = [body]
    finally:
        conn.close()
    try:
        return json.loads(b"".join(chunks).decode("utf-8", "replace"))
    except ValueError as e:
        raise ProviderFetchError(0, "respons katalog bukan JSON yang valid") from e


def parse_catalog(payload) -> list[CatalogModel]:
    raw = None
    if isinstance(payload, dict):
        for key in ("data", "models"):
            if isinstance(payload.get(key), list):
                raw = payload[key]
                break
    if raw is None:
        raise ProviderFetchError(0, "katalog provider tidak dikenali")
    out, seen = [], set()
    for item in raw:
        if isinstance(item, str):
            model_id = item.strip()
            meta = {}
        elif isinstance(item, dict):
            model_id = str(item.get("id") or item.get("name") or item.get("model") or "").strip()
            meta = item
        else:
            continue
        if not model_id or model_id in seen or len(model_id) > 128:
            continue
        seen.add(model_id)
        context = meta.get("context_window") or meta.get("context_length")
        out.append(CatalogModel(
            model_id=model_id,
            display_name=str(meta.get("display_name") or meta.get("name") or ""),
            capabilities={k: True for k in ("vision", "embedding", "structured_output")
                          if meta.get(k) is True},
            context_window=int(context) if isinstance(context, int) and context > 0 else None,
            input_price=meta.get("input_price") if isinstance(meta.get("input_price"), (int, float)) else None,
            output_price=meta.get("output_price") if isinstance(meta.get("output_price"), (int, float)) else None,
        ))
    return out


def simulation_catalog() -> list[CatalogModel]:
    return [
        CatalogModel("simulasi-ringan", "Simulasi Ringan", {}),
        CatalogModel("simulasi-seimbang", "Simulasi Seimbang", {"structured_output": True}),
        CatalogModel("simulasi-vision", "Simulasi Vision", {"vision": True}),
    ]


def network_allowed(db, settings: Settings, provider: AIProvider) -> bool:
    """Mode simulasi selalu zero-network; uji jaringan butuh izin admin eksplisit."""
    from . import mode_lock
    from .models import SystemSetting

    if provider.koneksi == "offline" or provider.tipe == "offline":
        return False
    if mode_lock.effective_mode(db, settings.profile) == "simulasi":
        return False
    if not mode_lock.network_allowed(db, settings.profile):
        return False
    row = db.get(SystemSetting, ALLOWED_EGRESS)
    return bool(row and row.value == "true")


def provider_key(settings: Settings, provider: AIProvider) -> str:
    if provider.api_key_env:
        import os
        value = os.environ.get(provider.api_key_env, "").strip()
        if value:
            return value
    if provider.api_key_enc:
        return SecretStore(settings.data_dir).decrypt(provider.api_key_enc)
    return ""


def _headers(provider: AIProvider, key: str) -> dict:
    if provider.auth_mode == "none" or not key:
        return {"Accept": "application/json"}
    return {"Accept": "application/json", "Authorization": f"Bearer {key}"}


def check_connection(db, settings: Settings, provider: AIProvider) -> dict:
    allow_net = network_allowed(db, settings, provider)
    try:
        key = provider_key(settings, provider)
    except SecretStoreError:
        return {"ok": False, "mode": "mock" if not allow_net else "jaringan",
                "status": "kunci_tidak_terbaca",
                "pesan": "API key tersimpan tidak dapat didekripsi; pasang ulang key"}
    if provider.auth_mode != "none" and not key:
        return {"ok": False, "mode": "mock" if not allow_net else "jaringan",
                "status": "tanpa_key", "pesan": "API key belum dipasang"}
    if not allow_net:
        return {"ok": True, "mode": "mock", "status": "mock", "model_count": 0,
                "pesan": "Mode simulasi/uji jaringan nonaktif: koneksi tidak dikirim"}
    try:
        target = egress_target(provider.endpoint, allow_loopback=provider.koneksi == "lokal")
        t0 = time.monotonic()
        payload = _request_json(catalog_url(target.base), headers=_headers(provider, key),
                                timeout=min(provider.timeout_s, 15.0), target=target)
        models = parse_catalog(payload)
        return {"ok": True, "mode": "jaringan", "status": "ok",
                "model_count": len(models),
                "latency_ms": int((time.monotonic() - t0) * 1000)}
    except (ProviderConfigError, ProviderFetchError) as e:
        status = getattr(e, "status", 0)
        return {"ok": False, "mode": "jaringan",
                "status": "unauthorized" if status in (401, 403) else "gagal",
                "pesan": str(e)[:200]}
    except Exception as e:  # noqa: BLE001 - boundary must not 500 on transport
        timeout = "timeout" in type(e).__name__.lower()
        return {"ok": False, "mode": "jaringan",
                "status": "timeout" if timeout else "gagal",
                "pesan": f"koneksi provider gagal: {type(e).__name__}"[:200]}


def discover(db, settings: Settings, provider: AIProvider) -> tuple[list[CatalogModel], str]:
    """Kembalikan (model, mode). Mode simulasi memakai katalog mock lokal."""
    if not network_allowed(db, settings, provider):
        return simulation_catalog(), "mock"
    try:
        key = provider_key(settings, provider)
    except SecretStoreError as e:
        raise ProviderFetchError(
            0, "API key tersimpan tidak dapat didekripsi; pasang ulang key") from e
    target = egress_target(provider.endpoint, allow_loopback=provider.koneksi == "lokal")
    try:
        payload = _request_json(catalog_url(target.base), headers=_headers(provider, key),
                                timeout=min(provider.timeout_s, 20.0), target=target)
    except ProviderFetchError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ProviderFetchError(0, f"koneksi provider gagal: {type(e).__name__}") from e
    return parse_catalog(payload), "jaringan"


def upsert_models(db, provider: AIProvider, items: list[CatalogModel],
                  source: str = "discovery") -> dict:
    dilewati = max(0, len(items) - MAX_IMPORT_MODELS)
    items = items[:MAX_IMPORT_MODELS]
    existing = {m.model_id: m for m in
                db.query(AIModel).filter(AIModel.provider_id == provider.id).all()}
    seen = set()
    ditambah = diperbarui = 0
    for item in items:
        seen.add(item.model_id)
        row = existing.get(item.model_id)
        caps = json.dumps(item.capabilities or {}, ensure_ascii=False)
        if row is None:
            db.add(AIModel(provider_id=provider.id, model_id=item.model_id,
                           display_name=item.display_name, capabilities=caps,
                           context_window=item.context_window,
                           input_price=item.input_price, output_price=item.output_price,
                           source=source, synced_at=utcnow()))
            ditambah += 1
        else:
            row.display_name = item.display_name or row.display_name
            row.capabilities = caps
            row.context_window = item.context_window if item.context_window is not None else row.context_window
            row.input_price = item.input_price if item.input_price is not None else row.input_price
            row.output_price = item.output_price if item.output_price is not None else row.output_price
            row.available = True
            row.synced_at = utcnow()
            diperbarui += 1
    ditandai = 0
    if source == "discovery":
        # Model discovery yang hilang tidak dihapus agar riwayat analisis tetap utuh.
        for model_id, row in existing.items():
            if model_id not in seen and row.source == "discovery" and row.available:
                row.available = False
                ditandai += 1
    return {"ditambah": ditambah, "diperbarui": diperbarui,
            "tidak_tersedia": ditandai, "dilewati": dilewati}


def provider_public(row: AIProvider) -> dict:
    return {
        "id": row.id, "slug": row.slug, "nama": row.nama, "tipe": row.tipe,
        "endpoint": row.endpoint, "model": row.model, "enabled": row.enabled,
        "available": row.available, "catatan": row.catatan, "koneksi": row.koneksi,
        "auth_mode": row.auth_mode, "api_key_env": row.api_key_env,
        "has_key": bool(row.api_key_enc or row.api_key_env),
        "key_fingerprint": row.key_fingerprint,
        "timeout_s": row.timeout_s, "max_concurrency": row.max_concurrency,
        "max_input_tokens": row.max_input_tokens,
        "max_output_tokens": row.max_output_tokens,
        "budget_daily_tokens": row.budget_daily_tokens,
        "budget_monthly_tokens": row.budget_monthly_tokens,
        "last_test_at": row.last_test_at.isoformat() if row.last_test_at else None,
        "last_test_status": row.last_test_status,
        "last_test_latency_ms": row.last_test_latency_ms,
    }


def model_public(row: AIModel) -> dict:
    try:
        caps = json.loads(row.capabilities or "{}")
    except ValueError:
        caps = {}
    return {"id": row.id, "model_id": row.model_id,
            "display_name": row.display_name or row.model_id,
            "capabilities": caps, "context_window": row.context_window,
            "input_price": row.input_price, "output_price": row.output_price,
            "available": row.available, "source": row.source,
            "synced_at": row.synced_at.isoformat() if row.synced_at else None}


def load_routes(db) -> dict:
    from .models import SystemSetting

    row = db.get(SystemSetting, AI_ROUTES_KEY)
    if row is None or not row.value:
        return {}
    try:
        data = json.loads(row.value)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def route_public(db, task: str) -> dict:
    cfg = load_routes(db).get(task) or {}
    return {
        "task": task,
        "provider_slug": str(cfg.get("provider_slug") or ""),
        "model_id": str(cfg.get("model_id") or ""),
        "fallback_provider_slug": str(cfg.get("fallback_provider_slug") or ""),
        "fallback_model_id": str(cfg.get("fallback_model_id") or ""),
    }


def resolve_targets(db, task: str, default_slug: str = "",
                    default_model: str = "") -> list[dict]:
    """Target Primary→fallback untuk satu tugas. Konfigurasi hanya berisi slug/model."""
    route = route_public(db, task)
    primary = (route["provider_slug"] or default_slug or "").strip()
    primary_model = (route["model_id"] or (
        default_model if primary == default_slug else "") or "").strip()
    fallback = (route["fallback_provider_slug"] or "").strip()
    fallback_model = (route["fallback_model_id"] or "").strip()
    targets = [{"slug": primary, "model": primary_model, "role": "primary"}]
    if fallback and fallback != primary:
        targets.append({"slug": fallback, "model": fallback_model, "role": "fallback"})
    return targets


def save_route(db, payload: dict, user_id: int | None = None) -> dict:
    from .models import AIProvider, SystemSetting, utcnow  # noqa: F401

    task = str(payload.get("task", "")).strip()
    if task not in AI_TASKS:
        raise ProviderConfigError("task tidak dikenal")
    provider_slug = str(payload.get("provider_slug", "")).strip().lower()
    fallback_slug = str(payload.get("fallback_provider_slug", "")).strip().lower()
    if not provider_slug:
        raise ProviderConfigError("provider_slug wajib diisi")
    rows = {}
    for slug in {provider_slug, fallback_slug} - {""}:
        row = db.query(AIProvider).filter(
            AIProvider.slug == slug, AIProvider.deleted_at.is_(None)).one_or_none()
        if row is None:
            raise ProviderConfigError(f"provider {slug} tidak ditemukan")
        rows[slug] = row
    for slug, model_id in ((provider_slug, str(payload.get("model_id", "")).strip()),
                           (fallback_slug, str(payload.get("fallback_model_id", "")).strip())):
        if not slug or not model_id:
            continue
        model = db.query(AIModel).filter(
            AIModel.provider_id == rows[slug].id,
            AIModel.model_id == model_id).one_or_none()
        if model is None:
            raise ProviderConfigError(f"model {model_id} tidak ada pada provider {slug}")
        if not model.available:
            raise ProviderConfigError(f"model {model_id} ditandai tidak tersedia")
    routes = load_routes(db)
    routes[task] = {
        "provider_slug": provider_slug,
        "model_id": str(payload.get("model_id", "")).strip()[:128],
        "fallback_provider_slug": fallback_slug,
        "fallback_model_id": str(payload.get("fallback_model_id", "")).strip()[:128],
    }
    row = db.get(SystemSetting, AI_ROUTES_KEY)
    if row is None:
        db.add(SystemSetting(key=AI_ROUTES_KEY,
                             value=json.dumps(routes, ensure_ascii=False),
                             updated_by=user_id))
    else:
        row.value = json.dumps(routes, ensure_ascii=False)
        row.updated_by = user_id
    db.commit()
    return route_public(db, task)


def preview_provider(db, settings, provider_slug: str = "", model_id: str = ""):
    """Adapter untuk Playground/bandingkan; mode simulasi tidak pernah jaringan."""
    from . import mode_lock
    from .ai import EchoProvider, provider_from_row
    from .models import AIProvider

    slug = (provider_slug or "").strip()
    if not slug:
        row = None
    else:
        row = db.query(AIProvider).filter(
            AIProvider.slug == slug, AIProvider.deleted_at.is_(None)).one_or_none()
        if row is None:
            raise ProviderConfigError("provider tidak ditemukan")
        if not row.enabled:
            raise ProviderConfigError("provider nonaktif")
        if not row.available:
            raise ProviderConfigError("provider ditandai tidak tersedia")
        if row.koneksi != "offline" and (
                mode_lock.effective_mode(db, settings.profile) == "simulasi"
                or not mode_lock.network_allowed(db, settings.profile)):
            raise ProviderConfigError("provider jaringan diblokir pada mode simulasi/tanpa izin")
        if model_id:
            model = db.query(AIModel).filter(
                AIModel.provider_id == row.id, AIModel.model_id == model_id,
                AIModel.available.is_(True)).one_or_none()
            if model is None:
                raise ProviderConfigError("model tidak tersedia pada provider")
        adapter = provider_from_row(row, model_id or row.model, settings)
        return adapter, row.slug
    adapter = EchoProvider()
    return adapter, "echo"


def usage_summary(db, days: int = 30) -> dict:
    from .models import AIAnalysis
    cutoff = utcnow() - timedelta(days=days)
    rows = (db.query(AIAnalysis).filter(AIAnalysis.created_at >= cutoff)
            .order_by(AIAnalysis.id.desc()).limit(5000).all())
    per = {}
    lat = []
    for r in rows:
        k = (r.provider, r.model or "-")
        p = per.setdefault(k, {"provider": r.provider, "model": r.model or "-",
                               "request": 0, "gagal": 0, "token_in": 0, "token_out": 0})
        p["request"] += 1
        p["gagal"] += int(r.status == "error")
        p["token_in"] += r.token_in or 0
        p["token_out"] += r.token_out or 0
        if r.durasi_ms:
            lat.append(r.durasi_ms)
    lat.sort()

    def pct(q):
        return lat[min(len(lat) - 1, int(len(lat) * q))] if lat else 0

    return {"hari": days, "request": len(rows),
            "token_in": sum(r.token_in or 0 for r in rows),
            "token_out": sum(r.token_out or 0 for r in rows),
            "gagal": sum(1 for r in rows if r.status == "error"),
            "p50_ms": pct(0.5), "p95_ms": pct(0.95),
            "per_model": sorted(per.values(), key=lambda x: -x["request"]),
            "biaya": _cost_estimate(db, rows)}


def _cost_estimate(db, rows) -> dict:
    """Estimasi biaya dari harga katalog; bukan tagihan vendor."""
    from .models import AIProvider

    providers = {p.slug: p for p in db.query(AIProvider).all()}
    prices = {}
    total = known = 0.0
    unknown = 0
    per = {}
    for r in rows:
        key = (r.provider, r.model or "-")
        if key not in per:
            provider = providers.get(r.provider)
            model = None
            if provider is not None and r.model:
                model = db.query(AIModel).filter(
                    AIModel.provider_id == provider.id,
                    AIModel.model_id == r.model).one_or_none()
            prices[key] = (model.input_price if model else None,
                           model.output_price if model else None)
            per[key] = 0.0
        price_in, price_out = prices[key]
        if price_in is None and price_out is None:
            unknown += 1
            continue
        estimate = ((r.token_in or 0) / 1_000_000) * (price_in or 0) + \
                   ((r.token_out or 0) / 1_000_000) * (price_out or 0)
        per[key] += estimate
        total += estimate
        known += 1
    return {"mata_uang": "USD", "total": round(total, 6),
            "request_dengan_harga": int(known), "request_tanpa_harga": unknown,
            "per_model": [{"provider": k[0], "model": k[1], "estimasi": round(v, 6)}
                          for k, v in per.items()],
            "catatan": "Estimasi dari harga katalog, bukan tagihan vendor."}


def test_and_record(db, settings: Settings, provider: AIProvider) -> dict:
    result = check_connection(db, settings, provider)
    provider.last_test_at = utcnow()
    provider.last_test_status = str(result.get("status", "gagal"))[:24]
    provider.last_test_latency_ms = int(result.get("latency_ms", 0) or 0)
    return result
