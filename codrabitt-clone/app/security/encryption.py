"""Encryption utilities for sensitive data at rest.

Uses Fernet (symmetric authenticated encryption) from the cryptography library.
The encryption key must be provided via the ENCRYPTION_KEY environment variable.
Generate a key with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

import os
from cryptography.fernet import Fernet


def _get_fernet() -> Fernet:
    """Return a Fernet instance using the ENCRYPTION_KEY env var."""
    key = os.getenv("ENCRYPTION_KEY")
    if not key:
        raise RuntimeError(
            "ENCRYPTION_KEY environment variable is not set. "
            "Generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    if isinstance(key, str):
        key = key.encode()
    return Fernet(key)


def encrypt_token(plaintext: str | None) -> str | None:
    """Encrypt a plaintext token string. Returns None if input is None."""
    if plaintext is None:
        return None
    fernet = _get_fernet()
    return fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_token(ciphertext: str | None) -> str | None:
    """Decrypt a Fernet-encrypted token string. Returns None if input is None."""
    if ciphertext is None:
        return None
    fernet = _get_fernet()
    return fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
