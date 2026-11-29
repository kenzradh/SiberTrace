"""Headless browser smoke; works in CI or an isolated network namespace."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from fastapi.testclient import TestClient
from sibertrace.app import create_app
from sibertrace.config import Settings

DEFAULT_SCRATCH = "/scratch/browser-runtime"
STARTUP_TIMEOUT_S = 30


def _data_dir():
    configured = os.environ.get("SIBERTRACE_SMOKE_DATA")
    if configured:
        return configured
    if os.path.isdir("/scratch"):
        return DEFAULT_SCRATCH
    return tempfile.mkdtemp(prefix="sibertrace-smoke-")


def _binary(env, *candidates):
    configured = os.environ.get(env)
    if configured:
        return configured
    for candidate in candidates:
        found = shutil.which(candidate) or (
            candidate if os.path.isfile(candidate) else None)
        if found:
            return found
    raise SystemExit(f"{env} tidak ditemukan; set env ke path binary")


def _raise_address_space_limit() -> None:
    """Chromium aborts (SIGTRAP) under a small RLIMIT_AS; drop only that cap.

    Sandbox callers that cap address space for Python cannot reuse the same cap
    for Chromium, which reserves several GiB of virtual address space at start.
    """
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    if soft == resource.RLIM_INFINITY and hard == resource.RLIM_INFINITY:
        return
    resource.setrlimit(resource.RLIMIT_AS, (resource.RLIM_INFINITY,
                                            resource.RLIM_INFINITY))


def _wait_ready(checks: dict, log_dir: Path) -> None:
    pending = dict(checks)
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    errors = {}
    while pending and time.monotonic() < deadline:
        for label, (process, url) in list(pending.items()):
            if process.poll() is not None:
                raise RuntimeError(
                    f"{label} berhenti dini (exit {process.returncode}); "
                    f"lihat {log_dir}")
            try:
                with urllib.request.urlopen(url, timeout=1):
                    pending.pop(label)
            except OSError as exc:
                errors[label] = str(exc)
        if pending:
            time.sleep(.1)
    if pending:
        raise RuntimeError(
            f"startup timeout {STARTUP_TIMEOUT_S}s; pending={sorted(pending)}; "
            f"errors={errors}; logs={log_dir}")


def main():
    data_dir = _data_dir()
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    fixtures_path = Path(data_dir) / "browser-fixtures.json"
    source_fixtures = Path(__file__).parents[1] / "data" / "fixtures" / "sites.json"
    fixtures = json.loads(source_fixtures.read_text(encoding="utf-8"))
    fixtures["sites"].append({
        "url": "https://browser-e2e-baru.example/", "label": "ilegal",
        "label_hint": "judol", "status": 200,
        "headers": {"content-type": "text/html"},
        "html": "<html><head><title>browser-e2e-baru</title></head><body>"
                "slot gacor deposit bonus judi online togel taruhan</body></html>"})
    fixtures_path.write_text(json.dumps(fixtures, ensure_ascii=False),
                             encoding="utf-8")
    settings = Settings(data_dir=data_dir)
    with TestClient(create_app(settings)):
        password = settings.credentials_path.read_text().splitlines()[1].split()[1]
    chromium = _binary("SIBERTRACE_CHROMIUM", "/usr/lib/chromium/chromium",
                       "chromium", "chromium-browser")
    node = _binary("SIBERTRACE_NODE", "node")
    script = Path(__file__).with_name("browser_smoke.mjs")
    log_dir = Path(data_dir) / "browser-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    processes = []
    streams = []
    try:
        app_log = open(log_dir / "uvicorn.log", "ab", buffering=0)
        chrome_log = open(log_dir / "chromium.log", "ab", buffering=0)
        streams = [app_log, chrome_log]
        processes.append(subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "sibertrace.app:app",
             "--host", "127.0.0.1", "--port", "8765"],
            env=dict(os.environ, SIBERTRACE_DATA_DIR=data_dir,
                     SIBERTRACE_RATE_LIMIT_PER_MIN="10000",
                     SIBERTRACE_FIXTURES_FILE=str(fixtures_path)),
            stdout=app_log, stderr=subprocess.STDOUT))
        processes.append(subprocess.Popen(
            [chromium, "--headless", "--no-sandbox", "--disable-gpu",
             "--disable-dev-shm-usage", "--remote-debugging-port=9222",
             "--user-data-dir=" + os.path.join(data_dir, "chromium-profile"),
             "about:blank"],
            stdout=chrome_log, stderr=subprocess.STDOUT,
            preexec_fn=_raise_address_space_limit))
        _wait_ready({
            "aplikasi": (processes[0], "http://127.0.0.1:8765/healthz"),
            "Chromium CDP": (processes[1], "http://127.0.0.1:9222/json/version"),
        }, log_dir)
        subprocess.run([node, str(script)],
                       env=dict(os.environ, SMOKE_PASSWORD=password),
                       check=True, timeout=180)
    finally:
        for process in reversed(processes):
            process.terminate()
        for process in reversed(processes):
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for stream in streams:
            stream.close()


if __name__ == "__main__":
    main()
