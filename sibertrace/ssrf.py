"""Tameng jaringan: kebijakan IP publik, validasi DNS, guard fetch.

Mode `simulasi` tidak pernah menyentuh jaringan; modul ini melindungi mode
`investigasi`/`kompetisi`. Prinsip: blokir semua tujuan non-publik, revalidasi
setiap redirect (DNS rebinding), tanpa meneruskan cookie/kredensial aplikasi.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

_CGNAT = ipaddress.IPv4Network("100.64.0.0/10")
_ZERO = ipaddress.IPv4Network("0.0.0.0/8")


def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> tuple[bool, str]:
    if ip.is_unspecified:
        return False, "alamat tak dikenal (unspecified)"
    if ip.is_loopback:
        return False, "loopback"
    if ip.is_link_local:
        return False, "link-local (termasuk metadata cloud)"
    if ip.is_private:
        return False, "jaringan privat"
    if ip.is_reserved or ip.is_multicast:
        return False, "alamat khusus"
    if isinstance(ip, ipaddress.IPv4Address):
        if ip in _CGNAT:
            return False, "CGNAT"
        if ip in _ZERO:
            return False, "reserved 0.0.0.0/8"
    return True, "publik"


def check_host(host: str, port: int | None) -> tuple[bool, str]:
    """Periksa host+port sebelum fetch (tanpa resolusi DNS)."""
    if host in ("localhost",) or host.endswith((".local", ".internal", ".lan")):
        return False, "host lokal/internal"
    if port is not None and port not in (80, 443):
        return False, f"port {port} tidak diizinkan"
    return True, "ok"


def resolve_public(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Resolusi DNS; semua IP hasil resolusi harus publik (anti DNS rebinding).

    Mengembalikan daftar IP publik; melempar ValueError bila ada IP non-publik.
    """
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for _family, _type, _proto, _canon, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4mapped:
            ip = ip.ipv4mapped
        ok, _why = is_public_ip(ip)
        if not ok:
            raise ValueError(f"{host} teresolusi ke IP non-publik: {ip}")
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise ValueError(f"{host} tidak teresolusi")
    return ips


@dataclass
class FetchResult:
    status: int
    headers: dict[str, str]
    content: bytes
    final_url: str
    resolved_ips: list[str]


def fetch_guarded(url: str, max_bytes: int = 512_256, timeout_s: float = 10.0,
                  max_redirects: int = 3, user_agent: str = "SiberTrace/1.0 (investigasi)") -> FetchResult:
    """GET dengan guard SSRF: revalidasi host/IP untuk setiap hop redirect.

    Tanpa cookie, tanpa kredensial, batas ukuran konten. Hanya http/https.
    """
    import httpx

    current = url
    seen: list[str] = []
    with httpx.Client(timeout=timeout_s, follow_redirects=False,
                      headers={"User-Agent": user_agent, "Accept": "text/html,*/*"},
                      cookies=None) as client:
        for _hop in range(max_redirects + 1):
            p = urlsplit(current)
            if p.scheme not in ("http", "https"):
                raise ValueError(f"skema redirect tidak valid: {current}")
            host, port = p.hostname or "", p.port
            ok, why = check_host(host, port)
            if not ok:
                raise ValueError(f"redirect ke tujuan terlarang: {why}")
            ips = resolve_public(host)
            seen.extend(str(i) for i in ips)
            resp = client.get(current)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location", "")
                if not loc:
                    break
                current = httpx.URL(current).join(url=loc).unicode_string
                continue
            if len(resp.content) > max_bytes:
                resp.close()
                raise ValueError(f"respons melebihi batas {max_bytes} byte")
            return FetchResult(status=resp.status_code,
                               headers=dict(resp.headers),
                               content=resp.content,
                               final_url=str(resp.url),
                               resolved_ips=seen)
    raise ValueError("melebihi batas redirect")
