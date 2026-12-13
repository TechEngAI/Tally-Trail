"""One-time invite codes (contract §7), pure.

Format: "TT-" + 4 + "-" + 4 + "-" + 4 characters of Crockford base32 (no I, L, O, U).
Only SHA-256 of the normalised code is stored; the code itself is shown once, on approval.
"""

import re
import secrets

from app.core.encoding import sha256_hex

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
GROUPS = 3
GROUP_SIZE = 4
NORMALISED_PATTERN = re.compile(r"^TT[0-9A-HJKMNP-TV-Z]{12}$")
_CONFUSABLE = str.maketrans({"I": "1", "L": "1", "O": "0"})


def generate() -> str:
    """A new random code, e.g. TT-7KQ2-M9XD-4RPA."""
    groups = ["".join(secrets.choice(ALPHABET) for _ in range(GROUP_SIZE)) for _ in range(GROUPS)]
    return "TT-" + "-".join(groups)


def normalise(code: str) -> str | None:
    """Uppercase, drop spaces and dashes, map I/L -> 1 and O -> 0. None if it is not a code."""
    compact = re.sub(r"[\s-]", "", code.upper())
    if compact[:2] == "TT":
        compact = "TT" + compact[2:].translate(_CONFUSABLE)
    return compact if NORMALISED_PATTERN.match(compact) else None


def code_hash(code: str) -> str:
    """SHA-256 hex of the normalised code. Raises ValueError for something that is not a code."""
    normalised = normalise(code)
    if normalised is None:
        raise ValueError("not an invite code")
    return sha256_hex(normalised.encode("ascii"))
