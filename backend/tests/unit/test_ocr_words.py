"""to_words / from_words: identical to generator/tests/test_words.py, run on app/ocr/words.py."""

import random

import pytest

from app.ocr.words import from_words, to_words, to_words_upper


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (0, "zero"),
        (7, "seven"),
        (13, "thirteen"),
        (40, "forty"),
        (63, "sixty-three"),
        (100, "one hundred"),
        (163, "one hundred and sixty-three"),
        (1000, "one thousand"),
        (1005, "one thousand and five"),
        (1205, "one thousand two hundred and five"),
        (21_030, "twenty-one thousand and thirty"),
        (100_000, "one hundred thousand"),
    ],
)
def test_known_values(number: int, words: str) -> None:
    assert to_words(number) == words
    assert from_words(words) == number


def test_upper_variant() -> None:
    assert to_words_upper(718) == "SEVEN HUNDRED AND EIGHTEEN"


def test_round_trip_0_to_2000() -> None:
    for n in range(0, 2001):
        assert from_words(to_words(n)) == n, n
        assert from_words(to_words_upper(n)) == n, n


def test_round_trip_random_up_to_100000() -> None:
    rng = random.Random(7)  # noqa: S311 - test data, not crypto
    for n in [rng.randint(0, 100_000) for _ in range(50)]:
        assert from_words(to_words(n)) == n, n


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("ONE HUNDRED SIXTY THREE", 163),
        ("one   hundred  and   sixty-three", 163),
        ("Sixty Three", 63),
        ("seven hundred eighteen", 718),
        ("one thousand two hundred five", 1205),
        ("  ZERO ", 0),
    ],
)
def test_from_words_is_tolerant(text: str, number: int) -> None:
    assert from_words(text) == number


@pytest.mark.parametrize(
    "text",
    [
        "",
        "hundred",
        "thousand",
        "banana",
        "one hundred hundred",
        "two thousand thousand",
        "zero one",
    ],
)
def test_from_words_rejects_non_numbers(text: str) -> None:
    assert from_words(text) is None


def test_out_of_range_is_refused() -> None:
    with pytest.raises(ValueError):
        to_words(-1)
    with pytest.raises(ValueError):
        to_words(100_001)
