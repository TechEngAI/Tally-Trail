"""OcrResult: the strict shape of one read. Anything outside it makes the read invalid."""

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from app.ocr.schema import OcrResult

VALID: dict[str, Any] = {
    "legible": True,
    "pu_code": "SIM-00012",
    "figures": {
        "registered": 718,
        "accredited": 300,
        "votes_A": 63,
        "votes_B": 71,
        "votes_C": 69,
        "votes_D": 30,
        "votes_E": 59,
        "rejected": 8,
        "total_valid": 292,
        "total_cast": 300,
    },
    "words": {"registered": "SEVEN HUNDRED AND EIGHTEEN", "accredited": "THREE HUNDRED"},
}


def _with(path: tuple[str, ...], value: object) -> dict[str, Any]:
    data = copy.deepcopy(VALID)
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return data


def test_valid_example_passes() -> None:
    result = OcrResult.model_validate(VALID)
    assert result.figures.votes_A == 63
    assert result.words.registered == "SEVEN HUNDRED AND EIGHTEEN"
    assert result.words.votes_A is None  # a missing words key means null


def test_unreadable_values_are_null() -> None:
    data = _with(("figures", "votes_C"), None)
    data["pu_code"] = None
    result = OcrResult.model_validate(data)
    assert result.figures.votes_C is None
    assert result.pu_code is None


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("figures", "votes_A"), 63.0),
        (("figures", "votes_A"), 63.5),
        (("figures", "votes_A"), "63"),
        (("figures", "votes_A"), True),
        (("figures", "votes_A"), 100_001),
        (("figures", "votes_A"), -1),
        (("pu_code",), "SIM-12"),
        (("pu_code",), "sim-00012"),
        (("pu_code",), "SIM-000123"),
        (("pu_code",), 12),
        (("legible",), "yes"),
        (("words", "votes_A"), "X" * 121),
        (("words", "votes_A"), 63),
    ],
    ids=[
        "float-figure",
        "fractional-figure",
        "string-figure",
        "bool-figure",
        "figure-over-100000",
        "negative-figure",
        "short-pu-code",
        "lowercase-pu-code",
        "long-pu-code",
        "numeric-pu-code",
        "string-legible",
        "words-too-long",
        "number-in-words",
    ],
)
def test_out_of_shape_values_fail(path: tuple[str, ...], value: object) -> None:
    with pytest.raises(ValidationError):
        OcrResult.model_validate(_with(path, value))


def test_figure_of_exactly_100000_passes() -> None:
    assert OcrResult.model_validate(_with(("figures", "total_cast"), 100_000))


@pytest.mark.parametrize("where", [(), ("figures",), ("words",)])
def test_extra_key_fails(where: tuple[str, ...]) -> None:
    data = copy.deepcopy(VALID)
    target = data
    for key in where:
        target = target[key]
    target["verdict"] = "valid"
    with pytest.raises(ValidationError):
        OcrResult.model_validate(data)


def test_missing_figure_key_fails() -> None:
    data = copy.deepcopy(VALID)
    del data["figures"]["rejected"]
    with pytest.raises(ValidationError):
        OcrResult.model_validate(data)
