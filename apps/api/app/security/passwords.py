"""Password hashing helpers using Argon2id."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.low_level import Type

# These parameters follow the second recommended argon2-cffi profile while keeping
# authentication practical on development machines. Stored hashes carry their own
# parameters, so they can be transparently upgraded when this policy changes.
_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=64 * 1024,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def hash_password(password: str) -> str:
    """Return an Argon2id hash for a validated plaintext password."""

    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password without allowing malformed hashes to escape."""

    try:
        return _PASSWORD_HASHER.verify(password_hash, password)
    except (InvalidHashError, VerificationError, VerifyMismatchError):
        return False


def verify_and_update_password(password: str, password_hash: str) -> tuple[bool, str | None]:
    """Verify a password and return a replacement hash when its policy is stale."""

    if not verify_password(password, password_hash):
        return False, None
    if _PASSWORD_HASHER.check_needs_rehash(password_hash):
        return True, hash_password(password)
    return True, None
