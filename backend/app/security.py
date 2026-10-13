"""Password hashing and bearer tokens.

Hashing is Argon2id via pwdlib, the algorithm pwdlib picks as `recommended()`.
Tokens are JWTs signed with JWT_SECRET (HS256) carrying the user id in `sub`
and an expiry in `exp`.

Plaintext passwords are never stored and never logged. A hash is one-way: a
leaked `users` table does not hand an attacker anyone's password.
"""
import os
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = int(os.environ.get("JWT_EXPIRE_MINUTES", "1440"))  # 24h

JWT_SECRET = os.environ.get("JWT_SECRET", "")
if not JWT_SECRET:
    # Failing here is deliberate. An empty secret signs tokens anybody can
    # forge, and that is worse than not starting. docker-compose sets this;
    # outside Docker, `cp .env.example .env` does.
    raise RuntimeError("JWT_SECRET is not set. Copy backend/.env.example to backend/.env.")

_hasher = PasswordHash.recommended()

# Verified against when no user matches, so that a login for an unknown email
# costs the same time as one for a known email. Without it, response time
# leaks which addresses have accounts.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Check a password against a stored hash.

    A NULL hash (the seeded demo user) can never be verified into: there is no
    password that matches, so the account is unreachable through login.
    """
    if password_hash is None:
        _hasher.verify(password, _DUMMY_HASH)  # keep the timing uniform
        return False
    try:
        return _hasher.verify(password, password_hash)
    except Exception:
        # A malformed or unknown-algorithm hash is a failed login, not a 500.
        return False


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        # `sub` is a string by JWT convention, and PyJWT validates the type.
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=JWT_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def user_id_from_token(token: str) -> int | None:
    """Return the user id in a valid token, or None if it is bad in any way.

    Covers a wrong signature, an expired token, a missing `sub`, and outright
    garbage. The caller turns None into a 401; it never needs to know which.
    """
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        return None
