"""Konfigurasi SiberTrace (environment variables, tanpa rahasia bawaan)."""
from __future__ import annotations

from pathlib import Path

from pydantic import PrivateAttr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROFILES = ("simulasi", "investigasi", "kompetisi")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIBERTRACE_", env_file=".env", extra="ignore")
    _network_breaker: object = PrivateAttr(default=None)

    @property
    def network_breaker_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        # Pemutus darurat dipakai bersama seluruh worker profil yang sama.
        return p / f"breaker_{self._profile}.sqlite3"

    @property
    def network_breaker(self):
        if self._network_breaker is None:
            from .ssrf import DbNetworkBreaker
            self._network_breaker = DbNetworkBreaker(
                self.network_breaker_path, self.network_breaker_threshold)
        return self._network_breaker

    # Profil data (isolasi): simulasi | investigasi | kompetisi.
    # Profil menentukan berkas DB + direktori bukti; mode aktif wajib sama.
    profile: str = "simulasi"
    data_dir: str = "sibertrace_data"

    # Sesi & keamanan
    session_ttl_s: int = 12 * 3600
    rate_limit_per_min: int = 120
    max_body_bytes: int = 1_000_000
    password_min_len: int = 8
    csrf_enforce: bool = True

    # Sisir / pipeline
    max_response_bytes: int = 512 * 1024
    timeout_s: float = 10.0
    max_total_seconds: float = 30.0
    max_redirects: int = 3
    max_decompress_ratio: float = 20.0
    network_breaker_threshold: int = 5
    pipeline_concurrency: int = 3
    pipeline_max_attempts: int = 3
    pipeline_version: int = 1
    retry_backoff_s: float = 1.0
    job_lease_seconds: int = 180
    rintis_stale_seconds: int = 300
    max_text_chars: int = 200_000

    # AI
    ai_default_provider: str = "none"  # none | echo | ollama | deepseek
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"
    deepseek_api_key_env: str = "DEEPSEEK_API_KEY"
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    ai_max_chars: int = 4000
    ai_max_output_tokens: int = 256
    ai_confidence_min: float = 0.7
    ai_max_adjust: float = 10.0
    ai_daily_token_budget: int = 200_000
    ai_min_deterministic_score: int = 40
    ai_max_deterministic_score: int = 75

    # Dataset fixture
    fixtures_file: str = "sites.json"

    # Kompetisi (konfigurasi jadwal saja — BUKAN bukti verifikasi aturan)
    comp_submit_start: str = "2026-12-05T00:00+07:00"
    comp_submit_end: str = "2026-12-06T00:00+07:00"

    @property
    def _profile(self) -> str:
        p = (self.profile or "simulasi").strip().lower()
        return p if p in PROFILES else "simulasi"

    @property
    def db_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        # Isolasi: tiap profil punya berkas DB sendiri.
        return p / f"sibertrace_{self._profile}.db"

    @property
    def evidence_dir(self) -> Path:
        p = Path(self.data_dir) / "evidence" / self._profile
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def credentials_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p / f"credentials_{self._profile}.txt"

    @property
    def backup_dir(self) -> Path:
        p = Path(self.data_dir) / "backups"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def fixtures_path(self) -> Path:
        return Path(__file__).parent / "data" / "fixtures" / self.fixtures_file

    @property
    def eval_fixtures_path(self) -> Path:
        return Path(__file__).parent / "data" / "fixtures" / "eval_sites.json"

    @property
    def bench_dir(self) -> Path:
        p = Path(self.data_dir) / "bench"
        p.mkdir(parents=True, exist_ok=True)
        return p
