"""Opaque bearer secrets: generation, format checks and at-rest digests.

Tokens are 256-bit random values. Only SHA-256 digests are stored: a fast hash is
correct for high-entropy secrets (no guessing to slow down), and a leaked database
yields no usable token. Prefixes separate the kinds, so an access token can never be
presented as a refresh token or an invite code, and secret scanners can spot them.
"""

import hashlib
import hmac
import re
import secrets

ACCESS_PREFIX = "blat_"
REFRESH_PREFIX = "blrt_"
INVITE_PREFIX = "blinv_"
RECOVERY_PREFIX = "blrc_"

_BODY = r"[A-Za-z0-9_-]{43}"
_PATTERNS = {
    prefix: re.compile(re.escape(prefix) + _BODY)
    for prefix in (ACCESS_PREFIX, REFRESH_PREFIX, INVITE_PREFIX, RECOVERY_PREFIX)
}


def new_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def well_formed(token: str, prefix: str) -> bool:
    return len(token) < 100 and _PATTERNS[prefix].fullmatch(token) is not None


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)
