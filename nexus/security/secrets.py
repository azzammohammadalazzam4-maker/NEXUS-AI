"""Secret handling.

Provider API keys are encrypted at rest with Fernet. The encryption key is
derived from ``NEXUS_SECRET_KEY`` when set, otherwise a random key file is
generated inside the NEXUS home directory with restrictive permissions.

Secrets are never returned by the API, never written to logs, and never
included in error messages.
"""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from nexus.errors import ConfigError
from nexus.logging_setup import get_logger

logger = get_logger(__name__)


def _derive_key(secret: str) -> bytes:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


class SecretBox:
    def __init__(self, home: Path, secret_key: str = "") -> None:
        self.home = home
        self._fernet = Fernet(self._load_key(secret_key))

    def _load_key(self, secret_key: str) -> bytes:
        if secret_key:
            return _derive_key(secret_key)
        key_file = self.home / "secret.key"
        if key_file.exists():
            return key_file.read_bytes().strip()
        key = Fernet.generate_key()
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_bytes(key)
        try:
            os.chmod(key_file, 0o600)
        except OSError:  # pragma: no cover - platform dependent
            pass
        logger.info("generated local secret key at %s", key_file)
        return key

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str | None) -> str:
        if not token:
            return ""
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise ConfigError(
                "Stored provider credential cannot be decrypted with the current secret key"
            ) from exc

    def mask(self, token: str | None) -> str:
        """Return a non-reversible hint that a credential exists."""
        value = self.decrypt(token)
        if not value:
            return ""
        return f"••••{value[-4:]}" if len(value) > 4 else "••••"
