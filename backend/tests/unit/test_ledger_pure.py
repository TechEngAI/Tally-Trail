import pytest

from app.core.encoding import b64url_decode
from app.ledger import keys
from app.ledger.events import EventType
from app.ledger.service import check_actor, check_payload
from app.ledger.verify import verify_ed25519

# Typed in from docs/api-contract.md §14.
CONTRACT_EVENT_TYPES = [
    "LOGIN",
    "ORG_REQUESTED",
    "ORG_APPROVED",
    "ORG_SUSPENDED",
    "ELECTION_CREATED",
    "ELECTION_UPDATED",
    "INVITE_PROPOSED",
    "INVITE_APPROVED",
    "INVITE_REVOKED",
    "INVITE_ACCEPTED",
    "ASSIGNMENT_CREATED",
    "ASSIGNMENT_REVOKED",
    "DEVICE_REGISTERED",
    "DEVICE_REVOKED",
    "UPLOAD",
    "UPLOAD_REJECTED",
    "EXTRACTION",
    "FLAG",
    "UNIT_CLOSED",
    "CLOSURE_CONFIRMED",
    "CLOSURE_DISPUTED",
    "UNIT_REVEALED",
    "EXPORT_REQUESTED",
    "EXPORT_READY",
    "MERKLE_ROOT",
]


def test_event_types_match_contract() -> None:
    assert [e.value for e in EventType] == CONTRACT_EVENT_TYPES


@pytest.mark.parametrize(
    "payload",
    [
        {"pin": "1"},
        {"a": {"pin": "1"}},
        {"a": [{"b": {"Refresh_Token": "x"}}]},
        {"PASSWORD": "x"},
        {"one_time_code": "TT-AAAA-BBBB-CCCC"},
        {"seed": "x"},
    ],
)
def test_secret_keys_rejected_at_any_depth(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="secret key"):
        check_payload(payload)


def test_float_rejected_with_path() -> None:
    with pytest.raises(ValueError, match=r"\$\.a\.b"):
        check_payload({"a": {"b": 1.5}})


def test_non_dict_rejected() -> None:
    with pytest.raises(ValueError, match="dict"):
        check_payload([1, 2])


def test_valid_payload_returns_canonical_bytes() -> None:
    assert check_payload({"b": 1, "a": "é"}) == '{"a":"é","b":1}'.encode()


@pytest.mark.parametrize("actor", ["OFF-3a9c1f", "ADM-77b2e0", "system"])
def test_good_actors_accepted(actor: str) -> None:
    check_actor(actor)


@pytest.mark.parametrize("actor", ["Amina Bello", "OFF-3A9C1F", "OFF-3a9c1", "SYSTEM", ""])
def test_bad_actors_rejected(actor: str) -> None:
    with pytest.raises(ValueError):
        check_actor(actor)


def test_server_key_signs_and_verifies() -> None:
    signature = keys.sign(b"hello")
    assert len(b64url_decode(signature)) == 64
    assert len(b64url_decode(keys.public_key_b64url())) == 32
    assert verify_ed25519(keys.public_key_b64url(), b"hello", signature)
    assert not verify_ed25519(keys.public_key_b64url(), b"hellO", signature)
    assert not verify_ed25519("not-a-key", b"hello", signature)


def test_generated_seed_is_32_bytes_and_differs() -> None:
    seed1, public1 = keys.generate_seed()
    seed2, _ = keys.generate_seed()
    assert len(b64url_decode(seed1)) == 32
    assert len(b64url_decode(public1)) == 32
    assert seed1 != seed2
