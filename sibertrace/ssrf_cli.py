"""CLI isolasi jaringan: baca JSON dari stdin, jalankan fetch_guarded, cetak JSON."""
from __future__ import annotations

import base64
import json
import sys

from .ssrf import fetch_guarded


def main() -> int:
    try:
        req = json.load(sys.stdin)
        res = fetch_guarded(
            req["url"], max_bytes=int(req.get("max_bytes", 512_256)),
            timeout_s=float(req.get("timeout_s", 10.0)),
            max_redirects=int(req.get("max_redirects", 3)),
            max_total_seconds=req.get("max_total_seconds"),
            max_decompress_ratio=float(req.get("max_decompress_ratio", 20.0)),
        )
        print(json.dumps({
            "status": res.status, "headers": res.headers,
            "content_b64": base64.b64encode(res.content).decode(),
            "final_url": res.final_url, "resolved_ips": res.resolved_ips,
        }))
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
