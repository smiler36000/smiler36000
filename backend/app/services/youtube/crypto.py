"""Encryption at rest for Google tokens and upload session addresses.

The `cryptography` package isn't installed in ClipPilot's environment, and
adding a package needs the owner's approval, so this uses only the Python
standard library, in a standard encrypt-then-MAC construction:

  master key (32 random bytes)
    -> enc_key = HMAC-SHA256(master, "clippilot-token-enc-v1")
    -> mac_key = HMAC-SHA256(master, "clippilot-token-mac-v1")
  nonce      = 16 random bytes per message
  keystream  = HMAC-SHA256(enc_key, nonce || counter) for counter = 0, 1, ...
  ciphertext = plaintext XOR keystream
  tag        = HMAC-SHA256(mac_key, "v1" || nonce || ciphertext)

Stored as "v1:" + base64url(nonce || ciphertext || tag). The tag is
checked (constant time) before anything is decrypted, so a changed or
swapped value is refused.

When the `cryptography` package is installed, new values use AES-256-GCM
instead ("v2:" + base64url(12-byte nonce || ciphertext+tag), key derived
from the same master key). Both formats are always readable, so installing
the package later needs no migration.

Master key: CLIPPILOT_TOKEN_KEY (base64 of 32 bytes), or a key generated
once into ClipPilotData/secrets/token.key (owner-only file permissions on
Linux). Losing that key means every user has to connect YouTube again;
nothing else is affected.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
import threading
from typing import Optional

logger = logging.getLogger(__name__)

PREFIX = "v1:"
PREFIX2 = "v2:"
NONCE = 16
TAG = 32
_lock = threading.Lock()
_key: Optional[bytes] = None


class TokenCryptoError(Exception):
    """A stored secret couldn't be decrypted (wrong key or changed data)."""


def _load_key() -> bytes:
    from app import config
    if config.TOKEN_KEY:
        try:
            raw = base64.urlsafe_b64decode(config.TOKEN_KEY + "=" * (-len(config.TOKEN_KEY) % 4))
        except Exception as e:  # noqa: BLE001
            raise TokenCryptoError("CLIPPILOT_TOKEN_KEY is not valid base64.") from e
        if len(raw) < 32:
            raise TokenCryptoError("CLIPPILOT_TOKEN_KEY must be at least 32 bytes (base64).")
        return raw
    path = config.SECRETS_DIR / "token.key"
    if path.is_file():
        raw = base64.urlsafe_b64decode(path.read_text(encoding="ascii").strip())
        if len(raw) >= 32:
            return raw
        raise TokenCryptoError(f"{path} is damaged; delete it and connect YouTube again.")
    config.SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(config.SECRETS_DIR, 0o700)
    except OSError:
        pass
    raw = secrets.token_bytes(32)
    tmp = path.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(base64.urlsafe_b64encode(raw).decode())
    os.replace(tmp, path)
    logger.info("Generated a new encryption key for stored YouTube tokens")
    return raw


def master_key() -> bytes:
    global _key
    with _lock:
        if _key is None:
            _key = _load_key()
        return _key


def reset_key_cache() -> None:
    """Tests: forget the cached key (after changing config)."""
    global _key
    with _lock:
        _key = None


def _subkeys(master: bytes):
    enc = hmac.new(master, b"clippilot-token-enc-v1", hashlib.sha256).digest()
    mac = hmac.new(master, b"clippilot-token-mac-v1", hashlib.sha256).digest()
    return enc, mac


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hmac.new(enc_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(out[:length])


def _aesgcm_class():
    """AES-256-GCM from the `cryptography` package, when it is installed."""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM
    except ImportError:
        return None


def _gcm_key(master: bytes) -> bytes:
    return hmac.new(master, b"clippilot-token-aesgcm-v2", hashlib.sha256).digest()


def encrypt(plaintext: Optional[str], key: Optional[bytes] = None, prefer_v2: bool = True) -> Optional[str]:
    """AES-256-GCM ("v2:") when `cryptography` is installed, else the
    standard-library scheme ("v1:"). decrypt() reads both."""
    if plaintext is None:
        return None
    master = key or master_key()
    data = plaintext.encode("utf-8")
    gcm = _aesgcm_class() if prefer_v2 else None
    if gcm is not None:
        nonce = secrets.token_bytes(12)
        ct = gcm(_gcm_key(master)).encrypt(nonce, data, b"clippilot-v2")
        return PREFIX2 + base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    enc_key, mac_key = _subkeys(master)
    nonce = secrets.token_bytes(NONCE)
    ct = bytes(a ^ b for a, b in zip(data, _keystream(enc_key, nonce, len(data))))
    tag = hmac.new(mac_key, b"v1" + nonce + ct, hashlib.sha256).digest()
    return PREFIX + base64.urlsafe_b64encode(nonce + ct + tag).decode("ascii")


def _decrypt_v2(token: str, master: bytes) -> str:
    gcm = _aesgcm_class()
    if gcm is None:
        raise TokenCryptoError("This token was encrypted with AES-GCM but the `cryptography` package isn't installed.")
    try:
        blob = base64.urlsafe_b64decode(token[len(PREFIX2):])
        return gcm(_gcm_key(master)).decrypt(blob[:12], blob[12:], b"clippilot-v2").decode("utf-8")
    except Exception as e:  # noqa: BLE001  (InvalidTag, bad base64, short data)
        raise TokenCryptoError("Stored token failed its integrity check (wrong key or changed data).") from e


def decrypt(token: Optional[str], key: Optional[bytes] = None) -> Optional[str]:
    if token is None:
        return None
    if token.startswith(PREFIX2):
        return _decrypt_v2(token, key or master_key())
    if not token.startswith(PREFIX):
        raise TokenCryptoError("Unknown token format.")
    try:
        blob = base64.urlsafe_b64decode(token[len(PREFIX):])
    except Exception as e:  # noqa: BLE001
        raise TokenCryptoError("Stored token is damaged.") from e
    if len(blob) < NONCE + TAG:
        raise TokenCryptoError("Stored token is damaged.")
    nonce, ct, tag = blob[:NONCE], blob[NONCE:-TAG], blob[-TAG:]
    enc_key, mac_key = _subkeys(key or master_key())
    if not hmac.compare_digest(tag, hmac.new(mac_key, b"v1" + nonce + ct, hashlib.sha256).digest()):
        raise TokenCryptoError("Stored token failed its integrity check (wrong key or changed data).")
    return bytes(a ^ b for a, b in zip(ct, _keystream(enc_key, nonce, len(ct)))).decode("utf-8")


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
