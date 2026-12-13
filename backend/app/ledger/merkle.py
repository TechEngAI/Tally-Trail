"""RFC 6962-style Merkle trees over ledger entry hashes (pure, standard library only).

leaf node  = SHA-256(0x00 || leaf)
inner node = SHA-256(0x01 || left || right)
An odd node at the end of a level is promoted unchanged to the next level.
"""

import hashlib
from collections.abc import Sequence


def _leaf(data: bytes) -> bytes:
    return hashlib.sha256(b"\x00" + data).digest()


def _node(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def _next_level(level: Sequence[bytes]) -> list[bytes]:
    paired = [_node(level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
    if len(level) % 2 == 1:
        paired.append(level[-1])  # promoted unchanged
    return paired


def merkle_root(leaves: Sequence[bytes]) -> str:
    """Root of the tree as lowercase hex. Raises ValueError on empty input."""
    if not leaves:
        raise ValueError("cannot build a Merkle tree with no leaves")
    level = [_leaf(leaf) for leaf in leaves]
    while len(level) > 1:
        level = _next_level(level)
    return level[0].hex()


def merkle_proof(leaves: Sequence[bytes], index: int) -> list[dict[str, str]]:
    """Audit path for leaf `index`, leaf level upwards: [{"side": "L"|"R", "hash": hex}, ...].

    `side` is where the sibling sits. Promoted nodes add no step. Raises ValueError/IndexError
    for empty input or an index out of range.
    """
    if not leaves:
        raise ValueError("cannot build a Merkle proof with no leaves")
    if not 0 <= index < len(leaves):
        raise IndexError(f"leaf index {index} out of range")
    proof: list[dict[str, str]] = []
    level = [_leaf(leaf) for leaf in leaves]
    position = index
    while len(level) > 1:
        if position % 2 == 1:
            proof.append({"side": "L", "hash": level[position - 1].hex()})
        elif position + 1 < len(level):
            proof.append({"side": "R", "hash": level[position + 1].hex()})
        level = _next_level(level)
        position //= 2
    return proof


def verify_proof(leaf: bytes, proof: list[dict[str, str]], root_hex: str) -> bool:
    """True if `proof` links `leaf` to `root_hex`. Never raises on malformed proofs."""
    try:
        current = _leaf(leaf)
        for step in proof:
            sibling = bytes.fromhex(step["hash"])
            if step["side"] == "L":
                current = _node(sibling, current)
            elif step["side"] == "R":
                current = _node(current, sibling)
            else:
                return False
    except (KeyError, ValueError, TypeError):
        return False
    return current.hex() == root_hex.lower()
