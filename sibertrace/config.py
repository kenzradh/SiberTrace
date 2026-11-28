"""Konfigurasi SiberTrace (environment variables, tanpa rahasia bawaan)."""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIBERTRACE_", env_file=".env", extra="ignore")

    # Lokasi data (DB, bukti, hasil benchmark). Default: <cwd>/sibertrace_data
    data_dir: str = "sibertrace_data"

    # Sesi & keamanan
    session_ttl_s: int = 12 * 3600
    rate_limit_per_min: int = 120
    max_body_bytes: int = 1_000_000
    password_min_len: int = 8

    # Sisir / pipeline
    max_response_bytes: int = 512 * 1024
    timeout_s: float = 10.0
    max_redirects: int = 3
    pipeline_concurrency: int = 3
    pipeline_max_attempts: int = 3
    pipeline_version: int = 1
    retry_backoff_s: float = 1.0
    max_text_chars: int = 200_000

    # AI
    ai_default_provider: str = "none"  # none | echo | ollama | deepseek
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"
    deepseek_api_key_env: str = "DEEPSEEK_API_KEY"
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    ai_max_chars: int = 4000
    ai_confidence_min: float = 0.7
    ai_max_adjust: float = 10.0
    ai_daily_token_budget: int = 200_000

    # Kompetisi (dapat dikonfigurasi ulang; jangan diubah sembarangan sebelum verifikasi aturan)
    comp_submit_start: str = "2026-12-05T00:00+07:00"
    comp_submit_end: str = "2026-12-06T00:00+07:00"

    @property
    def db_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p / "sibertrace.db"

    @property
    def evidence_dir(self) -> Path:
        p = Path(self.data_dir) / "evidence"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def fixtures_path(self) -> Path:
        return Path(__file__).parent / "data" / "fixtures" / "sites.json"

    @property
    def bench_dir(self) -> Path:
        p = Path(self.data_dir) / "bench"
        p.mkdir(parents=True, exist_ok=True)
        return p
