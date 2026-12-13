"""Canonical JSON (contract §1.7), used for signatures and hashes."""

import json

# Canonical JSON accepts arbitrary nested JSON-like input, so the parameter is `object`
# and every value is checked at runtime.


def _check(value: object, path: str) -> None:
    # float and its subclasses are rejected; bool (a subclass of int) is accepted.
    if isinstance(value, float):
        raise TypeError(f"float not allowed in canonical JSON at {path}")
    if value is None or isinstance(value, (str, int)):
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"non-string key {key!r} at {path}")
            _check(item, f"{path}.{key}")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _check(item, f"{path}[{index}]")
        return
    raise TypeError(f"type {type(value).__name__} not allowed in canonical JSON at {path}")


def canonical_json(value: object) -> bytes:
    """Serialise to canonical JSON bytes.

    Raises TypeError on floats, non-string keys, or any type other than
    dict, list, str, int, bool and None.
    """
    _check(value, "$")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
