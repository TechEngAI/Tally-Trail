"""Argon2id hashing for passwords (admins) and PINs (officers)."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)


def hash_secret(secret: str) -> str:
    """Argon2id hash of a password or PIN."""
    return _hasher.hash(secret)


def verify_secret(secret_hash: str, secret: str) -> bool:
    """True if `secret` matches `secret_hash`. Never raises on mismatch or a malformed hash."""
    try:
        return _hasher.verify(secret_hash, secret)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(secret_hash: str) -> bool:
    """True if the hash was made with different parameters than the current ones."""
    try:
        return _hasher.check_needs_rehash(secret_hash)
    except InvalidHashError:
        return True


# Verified against when the identifier is unknown, so response time does not reveal whether
# an account exists.
DUMMY_HASH = hash_secret("tallytrail-dummy-secret-never-matches")
