"""Local authentication primitives: PBKDF2 password hashing, session tokens."""
from __future__ import annotations

import hashlib
import hmac
import secrets

PBKDF2_ITERATIONS = 240_000


def hash_password(password: str, salt: str | None = None) -> str:
    """Return ``pbkdf2$iterations$salt$hash`` — plaintext is never stored."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time password check against a stored pbkdf2 string."""
    try:
        algo, iterations, salt, expected = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
    return hmac.compare_digest(digest.hex(), expected)


def hash_token(raw: str) -> str:
    """SHA-256 of a session token — only the hash is persisted."""
    return hashlib.sha256(raw.encode()).hexdigest()


def new_session_token() -> tuple[str, str]:
    """Return ``(raw_token, token_hash)``."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)
