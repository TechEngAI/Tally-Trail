"""Argon2id hashing for passwords (admins) and PINs (officers)."""

from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import AppEnv, get_settings


@dataclass(frozen=True)
class Argon2Params:
    time_cost: int
    memory_cost: int  # KiB
    parallelism: int


PRODUCTION_PARAMS = Argon2Params(time_cost=3, memory_cost=65536, parallelism=2)
# Cheap parameters for APP_ENV=test only, so the suite stays fast. Never used elsewhere.
TEST_PARAMS = Argon2Params(time_cost=1, memory_cost=8192, parallelism=1)


def argon2_params(app_env: AppEnv) -> Argon2Params:
    """Hashing parameters for an environment: TEST_PARAMS in tests, PRODUCTION_PARAMS otherwise."""
    return TEST_PARAMS if app_env == "test" else PRODUCTION_PARAMS


_params = argon2_params(get_settings().app_env)
_hasher = PasswordHasher(
    time_cost=_params.time_cost,
    memory_cost=_params.memory_cost,
    parallelism=_params.parallelism,
)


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
