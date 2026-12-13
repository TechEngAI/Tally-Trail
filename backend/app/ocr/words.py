"""Numbers as written on result sheets, in British English (pure, no dependencies).

to_words(163)  -> "one hundred and sixty-three"
to_words(1205) -> "one thousand two hundred and five"
from_words("ONE HUNDRED SIXTY THREE") -> 163   (tolerant of case, hyphens, spacing, missing "and")

The backend keeps an identical copy in backend/app/ocr/words.py (BE-12 parses OCR words with it).
"""

MAX_NUMBER = 100_000

_ONES = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
    "nineteen",
]  # fmt: skip
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SMALL = {word: value for value, word in enumerate(_ONES)}
_TEN_WORDS = {word: value * 10 for value, word in enumerate(_TENS) if word}


def _below_hundred(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    if not hundreds:
        return _below_hundred(rest)
    words = f"{_ONES[hundreds]} hundred"
    return f"{words} and {_below_hundred(rest)}" if rest else words


def to_words(n: int) -> str:
    """0–100,000 in words, lowercase. Raises ValueError outside that range."""
    if not 0 <= n <= MAX_NUMBER:
        raise ValueError(f"{n} is outside 0–{MAX_NUMBER}")
    if n < 1000:
        return _below_thousand(n)
    thousands, rest = divmod(n, 1000)
    words = f"{_below_thousand(thousands)} thousand"
    if not rest:
        return words
    # British usage: "one thousand and five", but "one thousand two hundred and five".
    return (
        f"{words} and {_below_hundred(rest)}" if rest < 100 else f"{words} {_below_thousand(rest)}"
    )


def to_words_upper(n: int) -> str:
    """Uppercase variant, as written on the sheet."""
    return to_words(n).upper()


def from_words(text: str) -> int | None:
    """Parse number words back to an integer (0–100,000), or None if it is not a number."""
    words_in = [t for t in text.lower().replace("-", " ").replace(",", " ").split() if t != "and"]
    if not words_in:
        return None
    if words_in == ["zero"]:
        return 0
    total = 0
    current = 0
    seen_thousand = False
    for word in words_in:
        if word in _SMALL and word != "zero":
            current += _SMALL[word]
        elif word in _TEN_WORDS:
            current += _TEN_WORDS[word]
        elif word == "hundred":
            if current == 0 or current >= 100:
                return None
            current *= 100
        elif word == "thousand":
            if current == 0 or seen_thousand:
                return None
            total += current * 1000
            current = 0
            seen_thousand = True
        else:
            return None
    value = total + current
    return value if 0 < value <= MAX_NUMBER else None
