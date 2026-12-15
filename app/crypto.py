"""HMAC-SHA256 session cookie signing and AES-256-GCM refresh token sealing."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

DAY_MS = 86_400_000


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


class TokenCrypto:
    """Matches Maiya's exact cryptographic primitives (HMAC-SHA256 + AES-256-GCM)."""

    def __init__(self, session_secret: str) -> None:
        self._secret = session_secret.encode("utf-8")
        key = hashlib.sha256((session_secret + ":tokens").encode("utf-8")).digest()
        self._aes = AESGCM(key)

    def sign(self, text: str) -> str:
        digest = hmac.new(self._secret, text.encode("utf-8"), hashlib.sha256).digest()
        return _b64u_encode(digest)

    def make_session_value(self, email: str, now_ms: int | None = None) -> str:
        ts = int(time.time() * 1000) if now_ms is None else now_ms
        payload = f"{email}|{ts + 14 * DAY_MS}"
        return f"{payload}|{self.sign(payload)}"

    def verify_session_value(self, raw: str, now_ms: int | None = None) -> str | None:
        parts = raw.split("|")
        if len(parts) != 3:
            return None
        email, exp_str, mac = parts
        try:
            exp = int(exp_str)
        except ValueError:
            return None
        expected = self.sign(f"{email}|{exp_str}")
        if not hmac.compare_digest(mac, expected):
            return None
        ts = int(time.time() * 1000) if now_ms is None else now_ms
        if exp < ts:
            return None
        return email

    def seal(self, plaintext: str) -> str:
        iv = os.urandom(12)
        ct_and_tag = self._aes.encrypt(iv, plaintext.encode("utf-8"), None)
        ct, tag = ct_and_tag[:-16], ct_and_tag[-16:]
        return ".".join(_b64u_encode(p) for p in (iv, tag, ct))

    def open(self, sealed: str) -> str:
        iv_s, tag_s, body_s = sealed.split(".")
        iv, tag, body = _b64u_decode(iv_s), _b64u_decode(tag_s), _b64u_decode(body_s)
        return self._aes.decrypt(iv, body + tag, None).decode("utf-8")
