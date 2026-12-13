"""Field reconciliation (BE-12): two OCR reads, the amounts in words and the typed totals.

Pure: takes values, returns values. Only verified values are ever compared across copies later.

Per field, in order:
1. Candidate: both reads present, non-null and equal; else none.
2. Words: read 1's words parsed to a number, if read 1 and read 2 words parse to the same number.
3. Confidence: HIGH if there is a candidate and (no words, or words == candidate); else LOW.
4. Verified (an independent human anchor agrees):
   - typed fields: HIGH and typed value == candidate;
   - registered: HIGH and candidate == the unit's registered voters on file;
   - votes_A..votes_E: all five HIGH and their sum == typed total_valid; then all five, else none.
5. IReV mock copies (no typed record): typed fields are verified when HIGH and the sheet's own
   identities hold on the candidates (total_valid == sum of votes, total_cast == total_valid +
   rejected); the votes' sum is compared with the HIGH total_valid candidate.
6. Final: the candidate if verified, else None.
"""

from dataclasses import dataclass
from typing import Literal

from app.ocr.schema import FIGURE_FIELDS, OcrResult
from app.ocr.words import from_words

Confidence = Literal["HIGH", "LOW"]

FIELDS: tuple[str, ...] = ("pu_code", *FIGURE_FIELDS)
TYPED_FIELDS: tuple[str, ...] = ("pu_code", "accredited", "total_valid", "rejected", "total_cast")
VOTE_FIELDS: tuple[str, ...] = ("votes_A", "votes_B", "votes_C", "votes_D", "votes_E")
FIELD_ORDER: dict[str, int] = {name: index for index, name in enumerate(FIELDS)}


def pu_code_number(code: str) -> int:
    """ "SIM-00012" -> 12 (pu_code is stored as its number, contract v1.3 §8)."""
    return int(code.removeprefix("SIM-"))


@dataclass(frozen=True)
class Typed:
    """Totals the uploader typed before seeing any OCR result (pu_code as its number)."""

    pu_code: int | None
    accredited: int | None
    total_valid: int | None
    rejected: int | None
    total_cast: int | None

    def value(self, field: str) -> int | None:
        if field not in TYPED_FIELDS:
            return None
        value: int | None = getattr(self, field)
        return value


@dataclass(frozen=True)
class FieldResult:
    field: str
    read1: int | None
    read2: int | None
    words: int | None
    typed: int | None
    final: int | None
    confidence: Confidence
    verified: bool


def _read_value(read: OcrResult | None, field: str) -> int | None:
    if read is None:
        return None
    if field == "pu_code":
        return pu_code_number(read.pu_code) if read.pu_code is not None else None
    value: int | None = getattr(read.figures, field)
    return value


def _words_value(read: OcrResult | None, field: str) -> int | None:
    if read is None or field == "pu_code":
        return None
    text: str | None = getattr(read.words, field)
    return from_words(text) if text is not None else None


def _identities_hold(candidates: dict[str, int | None]) -> bool:
    """The sheet's own arithmetic on the candidates (IReV rule 5); False if any is missing."""
    votes = [candidates[name] for name in VOTE_FIELDS]
    total_valid = candidates["total_valid"]
    rejected = candidates["rejected"]
    total_cast = candidates["total_cast"]
    if total_valid is None or rejected is None or total_cast is None:
        return False
    if any(vote is None for vote in votes):
        return False
    return total_valid == sum(v for v in votes if v is not None) and (
        total_cast == total_valid + rejected
    )


def reconcile(
    read1: OcrResult | None,
    read2: OcrResult | None,
    typed: Typed | None,
    registered_on_file: int,
) -> list[FieldResult]:
    """Reconcile one upload's fields. `typed` is None for IReV mock copies. Never raises."""
    read1s = {name: _read_value(read1, name) for name in FIELDS}
    read2s = {name: _read_value(read2, name) for name in FIELDS}
    candidates: dict[str, int | None] = {}
    words: dict[str, int | None] = {}
    high: dict[str, bool] = {}
    for name in FIELDS:
        one, two = read1s[name], read2s[name]
        candidates[name] = one if one is not None and one == two else None
        words_one, words_two = _words_value(read1, name), _words_value(read2, name)
        words[name] = words_one if words_one is not None and words_one == words_two else None
        candidate = candidates[name]
        high[name] = candidate is not None and (words[name] is None or words[name] == candidate)

    verified: dict[str, bool] = {}
    verified["registered"] = high["registered"] and candidates["registered"] == registered_on_file

    if typed is None:
        identities = _identities_hold(candidates)
        for name in TYPED_FIELDS:
            verified[name] = high[name] and identities
        votes_target = candidates["total_valid"] if high["total_valid"] else None
    else:
        for name in TYPED_FIELDS:
            typed_value = typed.value(name)
            verified[name] = (
                high[name] and typed_value is not None and typed_value == candidates[name]
            )
        votes_target = typed.total_valid

    vote_values = [candidates[name] for name in VOTE_FIELDS]
    votes_ok = (
        votes_target is not None
        and all(high[name] for name in VOTE_FIELDS)
        and sum(v for v in vote_values if v is not None) == votes_target
    )
    for name in VOTE_FIELDS:
        verified[name] = votes_ok

    results = []
    for name in FIELDS:
        is_verified = verified[name]
        results.append(
            FieldResult(
                field=name,
                read1=read1s[name],
                read2=read2s[name],
                words=words[name],
                typed=typed.value(name) if typed is not None else None,
                final=candidates[name] if is_verified else None,
                confidence="HIGH" if high[name] else "LOW",
                verified=is_verified,
            )
        )
    return results
