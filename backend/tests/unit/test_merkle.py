import hashlib

import pytest

from app.ledger.merkle import merkle_proof, merkle_root, verify_proof


def L(data: bytes) -> bytes:
    return hashlib.sha256(b"\x00" + data).digest()


def N(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def leaves(n: int) -> list[bytes]:
    # Leaves are 32 raw bytes, like hex-decoded entry hashes.
    return [hashlib.sha256(f"entry-{i}".encode()).digest() for i in range(n)]


def expected_root(n: int) -> bytes:
    """Hand-coded trees (odd nodes promoted unchanged)."""
    x = [L(leaf) for leaf in leaves(n)]
    if n == 1:
        return x[0]
    if n == 2:
        return N(x[0], x[1])
    if n == 3:
        return N(N(x[0], x[1]), x[2])
    if n == 5:
        return N(N(N(x[0], x[1]), N(x[2], x[3])), x[4])
    if n == 8:
        left = N(N(x[0], x[1]), N(x[2], x[3]))
        right = N(N(x[4], x[5]), N(x[6], x[7]))
        return N(left, right)
    raise AssertionError(n)


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8])
def test_root_matches_hand_coded_tree(n: int) -> None:
    assert merkle_root(leaves(n)) == expected_root(n).hex()


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8])
def test_every_proof_verifies(n: int) -> None:
    items = leaves(n)
    root = merkle_root(items)
    for index, leaf in enumerate(items):
        assert verify_proof(leaf, merkle_proof(items, index), root)


def test_proof_shapes_for_five_leaves() -> None:
    items = leaves(5)
    x = [L(leaf) for leaf in items]
    # Leaf 4 is promoted twice, then joins the left subtree at the top.
    assert merkle_proof(items, 4) == [{"side": "L", "hash": N(N(x[0], x[1]), N(x[2], x[3])).hex()}]
    assert merkle_proof(items, 2) == [
        {"side": "R", "hash": x[3].hex()},
        {"side": "L", "hash": N(x[0], x[1]).hex()},
        {"side": "R", "hash": x[4].hex()},
    ]
    assert merkle_proof(items, 0)[0] == {"side": "R", "hash": x[1].hex()}


def test_single_leaf_has_empty_proof() -> None:
    assert merkle_proof(leaves(1), 0) == []


@pytest.mark.parametrize("n", [2, 3, 5, 8])
def test_proof_with_one_flipped_byte_fails(n: int) -> None:
    items = leaves(n)
    root = merkle_root(items)
    proof = merkle_proof(items, n - 1)
    raw = bytearray.fromhex(proof[0]["hash"])
    raw[0] ^= 0x01
    tampered = [{**proof[0], "hash": raw.hex()}, *proof[1:]]
    assert not verify_proof(items[-1], tampered, root)


def test_wrong_leaf_or_root_fails() -> None:
    items = leaves(5)
    root = merkle_root(items)
    proof = merkle_proof(items, 1)
    assert not verify_proof(items[2], proof, root)
    flipped_root = ("0" if root[0] != "0" else "1") + root[1:]
    assert not verify_proof(items[1], proof, flipped_root)


def test_malformed_proof_is_false_not_error() -> None:
    items = leaves(3)
    root = merkle_root(items)
    assert not verify_proof(items[0], [{"side": "X", "hash": "00"}], root)
    assert not verify_proof(items[0], [{"side": "L", "hash": "zz"}], root)


def test_empty_input_raises() -> None:
    with pytest.raises(ValueError):
        merkle_root([])
    with pytest.raises(ValueError):
        merkle_proof([], 0)


def test_index_out_of_range_raises() -> None:
    with pytest.raises(IndexError):
        merkle_proof(leaves(3), 3)
