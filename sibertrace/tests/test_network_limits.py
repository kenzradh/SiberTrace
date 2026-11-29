import gzip
import ipaddress
import sys
import time

import httpx
import pytest

from sibertrace import ssrf


class Body(httpx.SyncByteStream):
    def __init__(self, data):
        self.data = data

    def __iter__(self):
        yield self.data


def fetch(body, headers=None, **kwargs):
    return ssrf.fetch_guarded(
        "https://fixture.example/", transport=httpx.MockTransport(
            lambda req: httpx.Response(200, headers=headers, stream=Body(body))),
        resolver=lambda host: [ipaddress.ip_address("8.8.8.8")], **kwargs)


@pytest.mark.parametrize("length", [None, "999999"])
def test_compression_ratio_uses_received_bytes(length):
    headers = {"content-encoding": "gzip"}
    if length:
        headers["content-length"] = length
    with pytest.raises(ssrf.NetworkBlocked, match="rasio"):
        fetch(gzip.compress(b"x" * 10000), headers, max_bytes=20000,
              max_decompress_ratio=2)


def test_total_deadline_checked_during_body(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(ssrf.time, "monotonic", lambda: clock[0])
    class SlowBody(httpx.SyncByteStream):
        def __iter__(self):
            yield b"first"
            clock[0] = 3.0
            yield b"last"
    with pytest.raises(ssrf.NetworkBlocked, match="waktu total"):
        ssrf.fetch_guarded(
            "https://fixture.example", max_total_seconds=2,
            resolver=lambda host: [ipaddress.ip_address("8.8.8.8")],
            transport=httpx.MockTransport(lambda req: httpx.Response(200, stream=SlowBody())))


@pytest.mark.parametrize("ratio", [0, -1, float("inf"), float("nan")])
def test_invalid_ratio_fails_closed(ratio):
    with pytest.raises(ssrf.NetworkBlocked, match="batas jaringan tidak valid"):
        fetch(b"ok", max_decompress_ratio=ratio)


def test_valid_gzip_and_identity_content():
    assert fetch(gzip.compress(b"hello"), {"content-encoding": "gzip"}).content == b"hello"
    assert fetch(b"hello").content == b"hello"


def test_decompressed_byte_cap():
    with pytest.raises(ssrf.NetworkBlocked, match="byte"):
        fetch(gzip.compress(b"x" * 10000), {"content-encoding": "gzip"},
              max_bytes=100, max_decompress_ratio=1000)


def test_truncated_compression_rejected():
    with pytest.raises(ssrf.NetworkBlocked):
        fetch(gzip.compress(b"hello")[:-4], {"content-encoding": "gzip"})


def test_isolated_child_is_killed_at_hard_deadline():
    started = time.monotonic()
    with pytest.raises(ssrf.NetworkBlocked, match="melebihi batas waktu"):
        ssrf._run_isolated("{}", 0.5,
                           command=[sys.executable, "-c",
                                    "import time; time.sleep(30)"])
    assert time.monotonic() - started < 5


def test_isolated_fetch_reports_hard_limit(monkeypatch):
    seen = {}

    class Proc:
        returncode = 0
        stdout = '{"status": 200, "headers": {}, "content_b64": "", "final_url": "https://x/", "resolved_ips": []}'
        stderr = ""

    def fake(payload, limit, command=None):
        seen["limit"] = limit
        return Proc()

    monkeypatch.setattr(ssrf, "_run_isolated", fake)
    ssrf.fetch_isolated("https://x/", 100, 2, 0, max_total_seconds=7)
    assert seen["limit"] == 7 + ssrf.SPAWN_MARGIN_S


def test_network_breaker_shared_across_pipeline_calls(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from sibertrace import pipeline
    from sibertrace.config import Settings
    settings = Settings(data_dir=str(tmp_path), profile="investigasi",
                        network_breaker_threshold=2)
    monkeypatch.setattr(pipeline, "current_mode", lambda *args: "investigasi")
    monkeypatch.setattr(pipeline.mode_lock, "network_allowed", lambda *args: True)
    monkeypatch.setattr("sibertrace.rekam.security_event", lambda *args: None)
    calls = []
    def failure(*args, **kwargs):
        calls.append(args[0])
        raise ssrf.NetworkBlocked("fixture connection failure")
    monkeypatch.setattr(ssrf, "fetch_isolated", failure)
    candidate = SimpleNamespace(url_normatif="https://fixture.example/")
    for _ in range(3):
        with pytest.raises(pipeline.StageError):
            pipeline.run_sisir(None, candidate, None, settings, {})
    assert len(calls) == 2
