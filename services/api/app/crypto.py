"""Encryption at rest for provider API keys (Fernet = AES-128-CBC + HMAC-SHA256)."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


class CryptoError(Exception):
    pass


def _fernet() -> Fernet:
    raw = get_settings().encryption_key
    if not raw:
        raise CryptoError("ENCRYPTION_KEY is not set")
    try:
        return Fernet(raw.encode())
    except (ValueError, TypeError):
        # Allow any passphrase: derive a valid 32-byte Fernet key from it.
        digest = hashlib.sha256(raw.encode()).digest()
        return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise CryptoError("Could not decrypt secret (wrong ENCRYPTION_KEY?)") from exc


def hint(value: str) -> str:
    """Last 4 characters only, so the dashboard can tell keys apart."""
    return "…" + value[-4:] if len(value) >= 8 else "…"
