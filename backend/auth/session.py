"""Signed HttpOnly session cookie and PKCE state helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


class SignedTokenCodec:
    """HMAC-SHA256 signed payload codec for session cookies and PKCE state."""

    def __init__(self, secret: str) -> None:
        self._key = hashlib.sha256(secret.encode("utf-8")).digest()

    def encode(self, payload: dict[str, Any], ttl_seconds: int) -> str:
        body = dict(payload)
        body["exp"] = int(time.time()) + ttl_seconds
        raw = _b64e(json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        sig = _b64e(hmac.new(self._key, raw.encode("ascii"), hashlib.sha256).digest())
        return f"{raw}.{sig}"

    def decode(self, token: str) -> dict[str, Any] | None:
        if "." not in token:
            return None
        raw, sig = token.split(".", 1)
        expected = _b64e(hmac.new(self._key, raw.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        try:
            data = json.loads(_b64d(raw).decode("utf-8"))
        except Exception:
            return None
        if int(data.get("exp") or 0) < int(time.time()):
            return None
        return data
