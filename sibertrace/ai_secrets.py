"""Penyimpanan rahasia provider AI.

API key dienkripsi dengan kunci terpisah dari database. Kunci dibuat otomatis
di berkas mode 0600, atau disediakan lewat env `SIBERTRACE_SECRET_KEY` (Fernet).
Tidak ada fallback plaintext.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

KEY_ENV = "SIBERTRACE_SECRET_KEY"


class SecretStoreError(ValueError):
    pass


class SecretStore:
    def __init__(self, data_dir: str | Path):
        self.path = Path(data_dir) / "secret.key"

    def _key(self) -> bytes:
        env = os.environ.get(KEY_ENV, "").strip()
        if env:
            try:
                Fernet(env.encode())
            except (ValueError, TypeError) as e:
                raise SecretStoreError(f"{KEY_ENV} bukan kunci Fernet valid") from e
            return env.encode()
        if self.path.exists():
            return self.path.read_bytes().strip()
        # First use: create the key next to the profile data, never inside the DB.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        key = Fernet.generate_key()
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(key)
        return key

    def encrypt(self, value: str) -> str:
        if not value:
            return ""
        return Fernet(self._key()).encrypt(value.encode()).decode()

    def decrypt(self, token: str) -> str:
        if not token:
            return ""
        try:
            return Fernet(self._key()).decrypt(token.encode()).decode()
        except InvalidToken as e:
            raise SecretStoreError("API key tidak dapat didekripsi; ganti key") from e

    @staticmethod
    def fingerprint(value: str) -> str:
        """Label pendek untuk UI; tidak cukup untuk merekonstruksi key."""
        if not value:
            return ""
        return "sha256:" + hashlib.sha256(value.encode()).hexdigest()[:12]