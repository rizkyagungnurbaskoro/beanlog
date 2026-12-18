"""Password hashing (Argon2id) and policy.

Parameters follow the OWASP Password Storage Cheat Sheet's Argon2id profile
(m = 19 MiB, t = 2, p = 1), chosen to fit the 256 MiB alpha container. Hashes carry
their parameters, so raising them later only needs ``needs_rehash`` on login.
"""

import threading
import unicodedata
from typing import Optional

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 12
MAX_LENGTH = 256

_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1, hash_len=32, salt_len=16, type=Type.ID)

# Each hash needs 19 MiB; the thread pool could run ~40 at once. Two at a time keeps a
# burst of logins far inside the 256 MiB container (others wait their turn).
_slots = threading.BoundedSemaphore(2)

# Verified against when the account does not exist, so unknown and known accounts
# take the same time.
_DUMMY_HASH = _hasher.hash("beanlog-timing-equaliser-not-a-password")

# A tiny local blocklist; there is no breached-password service in Phase 7A.
_COMMON = {
    "password1234", "123456789012", "qwertyuiopas", "passwordpassword", "beanlogbeanlog",
    "coffeecoffee", "iloveyou1234", "letmein12345", "welcome12345", "000000000000",
    "111111111111", "abcdefghijkl", "abc123abc123", "qwerty123456", "changeme1234",
}


def normalise(password: str) -> str:
    """NFC so the same password typed on different keyboards hashes the same."""
    return unicodedata.normalize("NFC", password)


def policy_problem(password: str, email_normalized: Optional[str] = None) -> Optional[str]:
    """Return an error code, or None when the password is acceptable (NIST 800-63B:
    length and blocklist, no composition rules)."""
    pw = normalise(password)
    if len(pw) < MIN_LENGTH:
        return "password_too_short"
    if len(pw) > MAX_LENGTH:
        return "password_too_long"
    if not pw.strip():
        return "password_blank"
    lowered = pw.lower()
    if lowered in _COMMON or len(set(lowered)) < 4:
        return "password_too_common"
    if email_normalized and (lowered == email_normalized or lowered == email_normalized.split("@")[0]):
        return "password_matches_email"
    return None


def hash_password(password: str) -> str:
    with _slots:
        return _hasher.hash(normalise(password))


def verify_password(stored_hash: Optional[str], password: str) -> bool:
    """Constant-work verification; ``stored_hash=None`` verifies against a dummy."""
    try:
        with _slots:
            ok = _hasher.verify(stored_hash or _DUMMY_HASH, normalise(password))
        return ok and stored_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


def derive_candidate(challenge: Optional[str], password: str) -> Optional[str]:
    """Recompute an Argon2id PHC string from public parameters and salt only."""
    import base64
    import re

    from argon2.low_level import hash_secret

    match = re.fullmatch(r"\$argon2id\$v=19\$m=(\d{1,6}),t=(\d{1,2}),p=(\d{1,2})\$([A-Za-z0-9+/]{22})",
                         challenge or "")
    if match:
        memory, iterations, lanes = map(int, match.groups()[:3])
        # An untrusted registration must never control unbounded verifier costs.
        if 0 < lanes <= 4 and 8 * lanes <= memory <= 65536 and 0 < iterations <= 6:
            salt = base64.b64decode(match[4] + "==")
            with _slots:
                return hash_secret(normalise(password).encode(), salt, iterations, memory, lanes, 32, Type.ID).decode()
    verify_password(None, password)
    return None
