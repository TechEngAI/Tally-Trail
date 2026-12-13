"""Identifiers: UUID v4 primary keys and public pseudonyms."""

import secrets
import uuid
from typing import Literal


def new_id() -> uuid.UUID:
    """A new random UUID v4."""
    return uuid.uuid4()


def new_pseudonym(prefix: Literal["OFF", "ADM"]) -> str:
    """A public pseudonym such as OFF-3a9c1f (6 lowercase hex characters from `secrets`)."""
    return f"{prefix}-{secrets.token_hex(3)}"
