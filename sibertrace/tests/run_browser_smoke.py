"""Headless browser smoke; works in CI or an isolated network namespace."""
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


def main():
    data_dir = _data_dir()
    settings = Settings(data_dir=data_dir)
    with TestClient(create_app(settings)):
        password = settings.credentials_path.read_text().splitlines()[1].split()[1]
    chromium = _binary("SIBERTRACE_CHROMIUM", "/usr/lib/chromium/chromium",
                       "chromium", "chromium-browser")
    node = _binary("SIBERTRACE_NODE", "node")
    script = Path(__file__).with_name("browser_smoke.mjs")
    processes = []
    try:
        processes.append(subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "sibertrace.app:app",
             "--host", "127.0.0.1", "--port", "8765"],
            env=dict(os.environ, SIBERTRACE_DATA_DIR=data_dir),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        processes.append(subprocess.Popen(
            [chromium, "--headless", "--no-sandbox", "--disable-gpu",
             "--disable-dev-shm-usage", "--remote-debugging-port=9222",
             "--user-data-dir=" + os.path.join(data_dir, "chromium-profile"),
             "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        for _ in range(100):
            try:
                urllib.request.urlopen("http://127.0.0.1:8765/healthz", timeout=1).close()
                urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("browser/app startup failed")
        subprocess.run([node, str(script)],
                       env=dict(os.environ, SMOKE_PASSWORD=password), check=True, timeout=120)
    finally:
        for process in reversed(processes):
            process.terminate()
        for process in reversed(processes):
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    main()
