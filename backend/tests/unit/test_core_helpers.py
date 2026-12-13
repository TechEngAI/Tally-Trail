import json
import re
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core.canonical import canonical_json
from app.core.encoding import b64url_decode, b64url_encode, sha256_hex
from app.core.ids import new_id, new_pseudonym
from app.core.time import from_iso, to_iso, utcnow


def _reference(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


# ---- canonical JSON ------------------------------------------------------------


def test_canonical_sorts_keys() -> None:
    assert canonical_json({"b": 1, "a": 2}) == b'{"a":2,"b":1}'


def test_canonical_sorts_nested_keys() -> None:
    value = {"z": {"y": 1, "x": [{"d": 1, "c": 2}]}, "a": None}
    assert canonical_json(value) == b'{"a":null,"z":{"x":[{"c":2,"d":1}],"y":1}}'


def test_canonical_keeps_unicode_unescaped() -> None:
    out = canonical_json({"name": "Àdùnní ✓"})
    assert out == '{"name":"Àdùnní ✓"}'.encode()
    assert b"\\u" not in out


@pytest.mark.parametrize("bad", [1.5, {"a": 0.0}, [1, 2.0], {"a": {"b": float("nan")}}])
def test_canonical_rejects_floats(bad: object) -> None:
    with pytest.raises(TypeError):
        canonical_json(bad)


def test_canonical_rejects_float_subclass() -> None:
    class MyFloat(float):
        pass

    with pytest.raises(TypeError):
        canonical_json({"a": MyFloat(1)})


def test_canonical_accepts_bool() -> None:
    assert canonical_json({"t": True, "f": False}) == b'{"f":false,"t":true}'


@pytest.mark.parametrize("bad", [{1: "a"}, {"a": (1, 2)}, {"a": b"x"}, {"a": {1, 2}}])
def test_canonical_rejects_other_types_and_non_string_keys(bad: object) -> None:
    with pytest.raises(TypeError):
        canonical_json(bad)


@pytest.mark.parametrize(
    "value",
    [
        {"seq": 1, "actor": "OFF-3a9c1f", "payload": {"b": [1, 2, {"y": None, "x": True}]}},
        ["é", "日本", {"k": '\n\t"quoted"'}],
        "plain",
        0,
        None,
        {"": {"nested": []}},
    ],
)
def test_canonical_matches_json_dumps_for_valid_input(value: object) -> None:
    assert canonical_json(value) == _reference(value)


# ---- time ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "dt",
    [
        datetime(2026, 12, 13, 9, 15, 2, 123456, tzinfo=UTC),
        datetime(2026, 12, 13, 9, 15, 2, tzinfo=UTC),
        datetime(2026, 1, 1, 0, 0, 0, 1, tzinfo=UTC),
    ],
)
def test_to_iso_has_six_decimals_and_z(dt: datetime) -> None:
    text = to_iso(dt)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z", text)
    assert from_iso(text) == dt


def test_to_iso_converts_other_offsets_to_utc() -> None:
    lagos = timezone(timedelta(hours=1))
    assert to_iso(datetime(2026, 12, 13, 10, 0, tzinfo=lagos)) == "2026-12-13T09:00:00.000000Z"


def test_to_iso_rejects_naive() -> None:
    with pytest.raises(ValueError, match="aware"):
        to_iso(datetime(2026, 12, 13))


def test_from_iso_accepts_z_and_offset() -> None:
    a = from_iso("2026-12-13T09:15:02.123456Z")
    b = from_iso("2026-12-13T09:15:02.123456+00:00")
    assert a == b
    assert a.tzinfo == UTC


def test_from_iso_rejects_naive() -> None:
    with pytest.raises(ValueError):
        from_iso("2026-12-13T09:15:02")


def test_utcnow_round_trips() -> None:
    now = utcnow()
    assert now.tzinfo is not None
    assert from_iso(to_iso(now)) == now


# ---- encoding and ids ----------------------------------------------------------


@pytest.mark.parametrize("data", [b"", b"\x00", b"ab", b"abc", bytes(range(64))])
def test_b64url_round_trip_without_padding(data: bytes) -> None:
    encoded = b64url_encode(data)
    assert "=" not in encoded
    assert "+" not in encoded and "/" not in encoded
    assert b64url_decode(encoded) == data
    assert b64url_decode(encoded + "=" * (-len(encoded) % 4)) == data


def test_b64url_decode_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        b64url_decode("not base64!!")


def test_sha256_hex() -> None:
    assert sha256_hex(b"abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_new_id_is_uuid4() -> None:
    assert new_id().version == 4


@pytest.mark.parametrize("prefix", ["OFF", "ADM"])
def test_new_pseudonym_format(prefix: str) -> None:
    pseudonym = new_pseudonym(prefix)  # type: ignore[arg-type]
    assert re.fullmatch(rf"{prefix}-[0-9a-f]{{6}}", pseudonym)
