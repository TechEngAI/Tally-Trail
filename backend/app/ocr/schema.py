"""The strict shape of one OCR read of a result sheet (AI-02).

The model only transcribes. Anything outside this shape (extra keys, floats, numbers given as
strings, out-of-range figures) makes the whole read invalid; nothing is coerced or repaired.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

MAX_FIGURE = 100_000
MAX_WORDS_LENGTH = 120
PU_CODE_PATTERN = r"^SIM-\d{5}$"

# Numeric fields of a result sheet, in sheet order (contract §8 `field` names, without pu_code).
FIGURE_FIELDS: tuple[str, ...] = (
    "registered",
    "accredited",
    "votes_A",
    "votes_B",
    "votes_C",
    "votes_D",
    "votes_E",
    "rejected",
    "total_valid",
    "total_cast",
)

Figure = Annotated[StrictInt, Field(ge=0, le=MAX_FIGURE)] | None
Words = Annotated[StrictStr, Field(max_length=MAX_WORDS_LENGTH)] | None


class OcrFigures(BaseModel):
    """Each figure as written: an integer 0–100,000, or null when unreadable. All keys required."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    registered: Figure
    accredited: Figure
    votes_A: Figure
    votes_B: Figure
    votes_C: Figure
    votes_D: Figure
    votes_E: Figure
    rejected: Figure
    total_valid: Figure
    total_cast: Figure


class OcrWords(BaseModel):
    """Each amount in words as written (≤ 120 chars), or null. A missing key means null."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    registered: Words = None
    accredited: Words = None
    votes_A: Words = None
    votes_B: Words = None
    votes_C: Words = None
    votes_D: Words = None
    votes_E: Words = None
    rejected: Words = None
    total_valid: Words = None
    total_cast: Words = None


class OcrResult(BaseModel):
    """A validated transcription of one sheet."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    legible: StrictBool
    pu_code: Annotated[StrictStr, Field(pattern=PU_CODE_PATTERN)] | None
    figures: OcrFigures
    words: OcrWords
