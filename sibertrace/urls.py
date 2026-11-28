"""Validasi URL & kunci deduplikasi sesuai aturan kompetisi IMPHNEN.

Aturan (diverifikasi dari imphnen.dev, 28 Nov 2026):
- satu link/domain; http/https, tanpa port, tanpa kredensial, bukan IP/localhost, <= 300 karakter
- bentuk catat (dedupe key): buang skema, "www.", huruf besar nama domain,
  query (?...), fragmen (#...), garis miring akhir. PATH tetap dihitung
  dan peka huruf besar-kecil.
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

MAX_LEN = 300
_DOMAIN_RE = re.compile(
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)


def _with_scheme(raw: str) -> str:
    s = raw.strip()
    return s if "://" in s else "https://" + s


def validate_competition_url(raw: str) -> str | None:
    """Kembalikan pesan error, atau None jika URL sah menurut aturan kompetisi."""
    s = raw.strip()
    if not s:
        return "URL kosong"
    if len(s) > MAX_LEN:
        return f"melebihi {MAX_LEN} karakter"
    url = _with_scheme(s)
    p = urlsplit(url)
    if p.scheme not in ("http", "https"):
        return "skema harus http atau https"
    if p.port:
        return "port tidak diizinkan"
    if p.username:
        return "nama pengguna/kredensial (userinfo) tidak diizinkan"
    host = p.hostname or ""
    if not host or not host.isascii():
        return "nama domain tidak valid"
    if host == "localhost" or host.endswith((".local", ".internal", ".lan")):
        return "localhost/jaringan internal tidak diizinkan"
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return "alamat IP tidak diizinkan"
    if not _DOMAIN_RE.fullmatch(host.lower()):
        return "nama domain tidak valid"
    return None


def dedupe_key(raw: str) -> str | None:
    """Bentuk catat kompetisi. None jika bukan URL http(s) yang bisa dinormalisasi."""
    s = raw.strip()
    if not s:
        return None
    p = urlsplit(_with_scheme(s))
    if p.scheme not in ("http", "https"):
        return None
    host = (p.hostname or "").lower()
    if not host:
        return None
    if host.startswith("www."):
        host = host[4:]
    path = p.path
    if path == "/":
        path = ""
    else:
        path = path.rstrip("/")
    return host + path


def normalize_url(raw: str) -> str | None:
    """URL normatif untuk penyimpanan: skema https, tanpa fragmen, tanpa www."""
    err = validate_competition_url(raw)
    if err:
        return None
    p = urlsplit(_with_scheme(raw.strip()))
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = p.path or ""
    if path == "/":
        path = ""
    elif path:
        path = path.rstrip("/")
    return f"https://{host}{path}"
