"""
Encryption at Rest — Phase 4.

Provides symmetric authenticated encryption (Fernet: AES-128-CBC + HMAC-SHA256)
for workspace secrets, integration credentials, and sensitive configuration
stored in the database.
"""

from __future__ import annotations

import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

logger = logging.getLogger(__name__)


def _get_fernet() -> Fernet:
    """
    Build a Fernet instance from DATA_ENCRYPTION_KEY if set, or deterministically
    derive a valid 32-byte URL-safe base64 key from JWT_SECRET_KEY.
    """
    raw_key = settings.DATA_ENCRYPTION_KEY
    if raw_key:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except Exception:
            # Derive valid Fernet key if arbitrary string was supplied
            digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    digest = hashlib.sha256(settings.JWT_SECRET_KEY.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_value(plaintext: str) -> str:
    """Encrypt a plaintext string and return a UTF-8 ciphertext token."""
    if plaintext is None:
        return ""
    f = _get_fernet()
    return f.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_value(ciphertext: str) -> str:
    """Decrypt a Fernet ciphertext token back to plaintext."""
    if not ciphertext:
        return ""
    f = _get_fernet()
    try:
        return f.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        logger.error("Failed to decrypt stored secret: invalid key or corrupted payload")
        raise ValueError("Unable to decrypt secret with current encryption key.") from exc
