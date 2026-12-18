"""Authenticated envelopes for local research outputs."""

import os
from base64 import b64decode
from secrets import token_bytes
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_MAGIC: Final = b"BCP-AES256-GCM\x01"
_NONCE_SIZE: Final = 12
OVERHEAD: Final = len(_MAGIC) + _NONCE_SIZE + 16


def artifact_cipher() -> AESGCM | None:
    """Obtain the configured AES-256 key, rejecting malformed or empty values."""
    encoded = os.environ.get("BCP_ARTIFACT_KEY")
    if encoded is None:
        return None
    try:
        key = b64decode(encoded, altchars=b"-_", validate=True)
    except ValueError:
        raise ValueError("Invalid artifact key") from None
    if len(key) != 32:
        raise ValueError("Invalid artifact key")
    return AESGCM(key)


def seal(cipher: AESGCM, name: str, data: bytes) -> bytes:
    """Bind the envelope version and logical, relative pathname to the ciphertext."""
    nonce = token_bytes(_NONCE_SIZE)
    return _MAGIC + nonce + cipher.encrypt(nonce, data, _MAGIC + name.encode("utf-8"))


def unseal(cipher: AESGCM, name: str, content: bytes) -> bytes:
    """Reject truncated, modified, relocated or incorrectly keyed artifacts."""
    if not content.startswith(_MAGIC) or len(content) < OVERHEAD:
        raise ValueError("Invalid artifact")
    split = len(_MAGIC) + _NONCE_SIZE
    nonce = content[len(_MAGIC) : split]
    try:
        return cipher.decrypt(nonce, content[split:], _MAGIC + name.encode("utf-8"))
    except InvalidTag:
        raise ValueError("Artifact authentication failed") from None
