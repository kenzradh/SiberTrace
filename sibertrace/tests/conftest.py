from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sibertrace.app import create_app
from sibertrace.config import Settings
from sibertrace import pipeline


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "worker_loop", lambda app: None)
    settings = Settings(_env_file=None, data_dir=str(tmp_path / "data"),
                        profile="simulasi", rate_limit_per_min=100_000)
    app = create_app(settings, run_seed=False)
    with TestClient(app):
        yield settings, app, None
    app.state.session_factory.kw["bind"].dispose()
