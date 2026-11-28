"""Tameng jaringan (ST-002).

Prinsip:
- Resolusi DNS divalidasi SEKALI, lalu koneksi di-PIN ke IP hasil validasi
  (mencegah DNS rebinding / perubahan resolusi antara cek dan connect).
- Batas ukuran diterapkan saat streaming (termasuk hasil dekompresi).
- Redirect dibatasi + divalidasi ulang per hop.
- Timeout total (bukan hanya per request).
- Tanpa cookie/kredensial; tidak memakai proxy environment.
- Pemeriksaan nyata dapat dijalankan di proses terpisah (isolasi).
- Circuit breaker darurat untuk menghentikan pemeriksaan beruntun.
"""
from __future__ import annotations

import ipaddress
import json
import math
import socket
import sqlite3
import subprocess
import sys
import time
import zlib
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

_CGNAT = ipaddress.IPv4Network("100.64.0.0/10")
_ZERO = ipaddress.IPv4Network("0.0.0.0/8")
SPAWN_MARGIN_S = 1.0  # batas keras child = deadline total + margin spawn/import


class NetworkBlocked(ValueError):
    """Tujuan/koneksi ditolak kebijakan keamanan."""


class DbNetworkBreaker:
    """Pemutus darurat bersama lintas worker, disimpan di SQLite.

    `BEGIN IMMEDIATE` membuat hitungan kegagalan serial antarproses sehingga
    ambang yang sama berlaku untuk seluruh worker, bukan per proses.
    """

    def __init__(self, path: str | Path, threshold: int = 5):
        self.path = Path(path)
        self.threshold = max(1, threshold)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS breaker_state "
                   "(id INTEGER PRIMARY KEY CHECK(id=1), failures INTEGER NOT NULL, "
                   "opened INTEGER NOT NULL)")
        return db

    def check(self) -> None:
        try:
            with closing(self._connect()) as db:
                row = db.execute(
                    "SELECT opened FROM breaker_state WHERE id=1").fetchone()
        except sqlite3.Error as e:
            raise NetworkBlocked(f"circuit breaker tidak tersedia: {e}") from e
        if row and row[0]:
            raise NetworkBlocked("circuit breaker jaringan terbuka")

    def _bump(self, failures: int | None) -> None:
        # Best effort: check() is the gate, a failed write only weakens early stop.
        try:
            with closing(self._connect()) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    if failures is None:
                        row = db.execute(
                            "SELECT failures FROM breaker_state WHERE id=1").fetchone()
                        count = (row[0] if row else 0) + 1
                        opened = int(count >= self.threshold)
                    else:
                        count, opened = failures, 0
                    db.execute("INSERT INTO breaker_state(id,failures,opened) "
                               "VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET "
                               "failures=excluded.failures, opened=excluded.opened",
                               (count, opened))
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
        except sqlite3.Error:
            pass

    def success(self) -> None:
        self._bump(failures=0)

    def failure(self) -> None:
        self._bump(failures=None)

    def reset(self) -> None:
        self._bump(failures=0)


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
    if not host:
        return False, "host kosong"
    if host in ("localhost",) or host.endswith((".local", ".internal", ".lan", ".localhost")):
        return False, "host lokal/internal"
    if port is not None and port not in (80, 443):
        return False, f"port {port} tidak diizinkan"
    return True, "ok"


def resolve_public(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Resolusi DNS; SEMUA IP hasil resolusi harus publik."""
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for _family, _type, _proto, _canon, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4mapped:
            ip = ip.ipv4mapped
        ok, _why = is_public_ip(ip)
        if not ok:
            raise NetworkBlocked(f"{host} teresolusi ke IP non-publik: {ip}")
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise NetworkBlocked(f"{host} tidak teresolusi")
    return ips


@dataclass
class FetchResult:
    status: int
    headers: dict[str, str]
    content: bytes
    final_url: str
    resolved_ips: list[str]


def _pinned_target(scheme: str, ip, port: int | None, path_q: str) -> str:
    host = str(ip)
    if isinstance(ip, ipaddress.IPv6Address):
        host = f"[{host}]"
    default = 443 if scheme == "https" else 80
    netloc = host if (port is None or port == default) else f"{host}:{port}"
    return f"{scheme}://{netloc}{path_q or '/'}"


def fetch_guarded(url: str, max_bytes: int = 512_256, timeout_s: float = 10.0,
                  max_redirects: int = 3, user_agent: str = "SiberTrace/1.0 (investigasi)",
                  *, max_total_seconds: float | None = None,
                  max_decompress_ratio: float = 20.0,
                  transport=None, resolver=resolve_public,
                  breaker: DbNetworkBreaker | None = None) -> FetchResult:
    """GET dengan guard SSRF + pin IP + batas streaming + timeout total."""
    import httpx

    if breaker is not None:
        breaker.check()
    total_limit = max_total_seconds if max_total_seconds is not None else timeout_s * (max_redirects + 1)
    if (max_bytes <= 0 or max_redirects < 0
            or any(not math.isfinite(v) or v <= 0
                   for v in (timeout_s, total_limit, max_decompress_ratio))):
        raise NetworkBlocked("batas jaringan tidak valid")
    deadline = time.monotonic() + total_limit
    current = url
    seen: list[str] = []

    for _hop in range(max_redirects + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise NetworkBlocked("batas waktu total habis")
        p = urlsplit(current)
        if p.scheme not in ("http", "https"):
            raise NetworkBlocked(f"skema tidak valid: {p.scheme}")
        host, port = p.hostname or "", p.port
        ok, why = check_host(host, port)
        if not ok:
            raise NetworkBlocked(f"tujuan terlarang: {why}")
        ips = resolver(host)
        seen.extend(str(i) for i in ips)
        path_q = p.path or "/"
        if p.query:
            path_q += "?" + p.query
        last_error: Exception | None = None
        for ip in ips:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise NetworkBlocked("batas waktu total habis")
            target = _pinned_target(p.scheme, ip, port, path_q)
            headers = {"User-Agent": user_agent, "Accept": "text/html,*/*",
                       "Accept-Encoding": "gzip, deflate",
                       "Host": host if port is None else f"{host}:{port}"}
            try:
                with httpx.Client(timeout=min(timeout_s, remaining), follow_redirects=False,
                                  trust_env=False, cookies=None, transport=transport) as client:
                    with client.stream("GET", target, headers=headers,
                                       extensions={"sni_hostname": host}) as resp:
                        if resp.status_code in (301, 302, 303, 307, 308):
                            loc = resp.headers.get("location", "")
                            if not loc:
                                raise NetworkBlocked("redirect tanpa location")
                            current = str(httpx.URL(current).join(url=loc))
                            break
                        enc = (resp.headers.get("content-encoding") or "").lower()
                        if enc not in ("", "identity", "gzip", "deflate"):
                            raise NetworkBlocked("encoding respons tidak didukung")
                        decoder = (zlib.decompressobj(31 if enc == "gzip" else 15)
                                   if enc in ("gzip", "deflate") else None)
                        buf = bytearray()
                        received = 0
                        for chunk in resp.iter_raw(chunk_size=16384):
                            if time.monotonic() >= deadline:
                                raise NetworkBlocked("batas waktu total habis")
                            received += len(chunk)
                            if received > max_bytes:
                                raise NetworkBlocked("respons mentah melebihi batas byte")
                            cap = max_bytes
                            if decoder is not None:
                                cap = min(cap, int(received * max_decompress_ratio))
                            allowance = cap - len(buf)
                            try:
                                decoded = (decoder.decompress(chunk, max(1, allowance + 1))
                                           if decoder is not None else chunk)
                            except zlib.error as e:
                                raise NetworkBlocked("kompresi respons tidak valid") from e
                            if len(decoded) > allowance:
                                reason = "rasio dekompresi" if cap < max_bytes else "byte dekompresi"
                                raise NetworkBlocked(f"respons melebihi batas {reason}")
                            buf.extend(decoded)
                            if decoder is not None and decoder.unused_data:
                                raise NetworkBlocked("kompresi respons memiliki data tambahan")
                        if time.monotonic() >= deadline:
                            raise NetworkBlocked("batas waktu total habis")
                        if decoder is not None and not decoder.eof:
                            raise NetworkBlocked("kompresi respons terpotong")
                        if breaker is not None:
                            breaker.success()
                        return FetchResult(status=resp.status_code,
                                           headers={k.lower(): v for k, v in resp.headers.items()},
                                           content=bytes(buf), final_url=str(resp.url),
                                           resolved_ips=seen)
            except NetworkBlocked:
                raise
            except Exception as e:  # noqa: BLE001
                last_error = e
                continue
        else:
            if breaker is not None:
                breaker.failure()
            if last_error is not None:
                raise NetworkBlocked(f"koneksi gagal: {last_error}") from last_error
            raise NetworkBlocked("tidak ada alamat IP yang dapat dihubungi")
        continue  # redirect diproses pada hop berikutnya
    raise NetworkBlocked("melebihi batas redirect")


def _run_isolated(payload: str, limit: float,
                  command: list[str] | None = None) -> subprocess.CompletedProcess:
    """Jalankan child dengan batas keras; TimeoutExpired membunuh proses."""
    cmd = command or [sys.executable, "-m", "sibertrace.ssrf_cli"]
    try:
        return subprocess.run(cmd, input=payload, capture_output=True, text=True,
                              timeout=limit, check=False)
    except subprocess.TimeoutExpired as e:
        raise NetworkBlocked("proses pemeriksaan jaringan melebihi batas waktu") from e


def fetch_isolated(url: str, max_bytes: int, timeout_s: float, max_redirects: int,
                   max_total_seconds: float | None = None,
                   max_decompress_ratio: float = 20.0) -> FetchResult:
    """Jalankan fetch_guarded di proses terpisah (isolasi dari proses utama)."""
    payload = json.dumps({
        "url": url, "max_bytes": max_bytes, "timeout_s": timeout_s,
        "max_redirects": max_redirects, "max_total_seconds": max_total_seconds,
        "max_decompress_ratio": max_decompress_ratio,
    })
    total = max_total_seconds or timeout_s * (max_redirects + 1)
    proc = _run_isolated(payload, total + SPAWN_MARGIN_S)
    if proc.returncode != 0:
        msg = (proc.stderr or "").strip().splitlines()
        raise NetworkBlocked(msg[-1] if msg else "pemeriksaan jaringan gagal")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise NetworkBlocked("keluaran proses jaringan tidak valid") from e
    import base64
    return FetchResult(status=int(data["status"]), headers=data.get("headers", {}),
                       content=base64.b64decode(data.get("content_b64", "")),
                       final_url=data.get("final_url", url),
                       resolved_ips=data.get("resolved_ips", []))
