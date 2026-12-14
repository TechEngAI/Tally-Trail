"""BE-12 reconciliation rules (pure, table-driven)."""

from dataclasses import dataclass, field
from typing import Any

import pytest

from app.ocr.schema import OcrResult
from app.ocr.words import to_words_upper
from app.services.reconcile import (
    FIELDS,
    TYPED_FIELDS,
    VOTE_FIELDS,
    FieldResult,
    Typed,
    reconcile,
)

SHEET: dict[str, int] = {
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
}
TYPED = Typed(pu_code=12, accredited=300, total_valid=292, rejected=8, total_cast=300)
ON_FILE = 718
ALL = set(FIELDS)
VOTES = set(VOTE_FIELDS)


def sheet(
    figures: dict[str, int | None] | None = None,
    words: dict[str, str | None] | None = None,
    pu_code: str | None = "SIM-00012",
    legible: bool = True,
) -> OcrResult:
    """A read of SHEET, with words matching each figure, and any overrides."""
    values: dict[str, Any] = {**SHEET, **(figures or {})}
    written: dict[str, Any] = {k: to_words_upper(v) for k, v in SHEET.items()}
    written.update(words or {})
    return OcrResult.model_validate(
        {"legible": legible, "pu_code": pu_code, "figures": values, "words": written}
    )


@dataclass
class Case:
    name: str
    read1: OcrResult | None = field(default_factory=sheet)
    read2: OcrResult | None = field(default_factory=sheet)
    typed: Typed | None = TYPED
    on_file: int = ON_FILE
    low: set[str] = field(default_factory=set)
    verified: set[str] = field(default_factory=lambda: set(ALL))


CASES = [
    Case("all agree -> HIGH and verified"),
    Case(
        "reads disagree -> LOW, and no party verified",
        read2=sheet({"votes_A": 68}),
        low={"votes_A"},
        verified=ALL - VOTES,
    ),
    Case(
        "words disagree with figure -> LOW",
        read1=sheet(words={"accredited": "THREE HUNDRED AND ONE"}),
        read2=sheet(words={"accredited": "THREE HUNDRED AND ONE"}),
        low={"accredited"},
        verified=ALL - {"accredited"},
    ),
    Case(
        "reads' words disagree with each other -> words ignored, still HIGH",
        read1=sheet(words={"accredited": "THREE HUNDRED AND ONE"}),
    ),
    Case(
        "unparseable words -> words ignored",
        read1=sheet(words={"rejected": "EIGTH"}),
        read2=sheet(words={"rejected": "EIGTH"}),
    ),
    Case(
        "typed mismatch -> HIGH but not verified",
        typed=Typed(pu_code=12, accredited=299, total_valid=292, rejected=8, total_cast=300),
        verified=ALL - {"accredited"},
    ),
    Case(
        "typed pu_code mismatch -> pu_code not verified",
        typed=Typed(pu_code=13, accredited=300, total_valid=292, rejected=8, total_cast=300),
        verified=ALL - {"pu_code"},
    ),
    Case(
        "one party unreadable in a read -> no party verified",
        read1=sheet({"votes_B": None}),
        low={"votes_B"},
        verified=ALL - VOTES,
    ),
    Case(
        "both reads agree on a misread party -> sum check fails, no party verified",
        read1=sheet({"votes_C": 96}),
        read2=sheet({"votes_C": 96}, words={"votes_C": None}),
        verified=ALL - VOTES,
    ),
    Case(
        "party sum != typed total_valid -> no party verified",
        typed=Typed(pu_code=12, accredited=300, total_valid=290, rejected=8, total_cast=300),
        verified=ALL - VOTES - {"total_valid"},
    ),
    Case("registered != file -> unverified", on_file=719, verified=ALL - {"registered"}),
    Case("both reads missing -> all LOW", read1=None, read2=None, low=ALL, verified=set()),
    Case("one read missing -> all LOW", read2=None, low=ALL, verified=set()),
    Case(
        "unreadable pu_code -> LOW",
        read1=sheet(pu_code=None),
        low={"pu_code"},
        verified=ALL - {"pu_code"},
    ),
    Case("legible false does not override the values", read1=sheet(legible=False)),
    # IReV mock copies: no typed record.
    Case("IREV: all agree and identities hold -> verified", typed=None),
    Case(
        "IREV: total_cast breaks its identity -> typed fields unverified, parties still verified",
        read1=sheet({"total_cast": 305}, words={"total_cast": None}),
        read2=sheet({"total_cast": 305}, words={"total_cast": None}),
        typed=None,
        verified=ALL - set(TYPED_FIELDS),
    ),
    Case(
        "IREV: parties don't sum to total_valid -> nothing typed or party verified",
        read1=sheet({"votes_E": 60}, words={"votes_E": None}),
        read2=sheet({"votes_E": 60}, words={"votes_E": None}),
        typed=None,
        verified={"registered"},
    ),
    Case(
        "IREV: total_valid LOW -> parties and typed fields unverified",
        read2=sheet({"total_valid": 293}),
        typed=None,
        low={"total_valid"},
        verified={"registered"},
    ),
]


def by_field(results: list[FieldResult]) -> dict[str, FieldResult]:
    return {r.field: r for r in results}


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_reconciliation_rules(case: Case) -> None:
    results = reconcile(case.read1, case.read2, case.typed, case.on_file)
    assert [r.field for r in results] == list(FIELDS)
    found = by_field(results)
    assert {name for name, r in found.items() if r.confidence == "LOW"} == case.low
    assert {name for name, r in found.items() if r.verified} == case.verified
    for name, result in found.items():
        # Final is the candidate when verified, otherwise null.
        assert (result.final is not None) == result.verified, name
        if result.verified:
            assert result.read1 == result.read2 == result.final


def test_all_agree_values_and_typed_slots() -> None:
    found = by_field(reconcile(sheet(), sheet(), TYPED, ON_FILE))
    assert found["accredited"] == FieldResult("accredited", 300, 300, 300, 300, 300, "HIGH", True)
    assert found["votes_A"] == FieldResult("votes_A", 63, 63, 63, None, 63, "HIGH", True)
    # pu_code is carried as its number and has no words.
    assert found["pu_code"] == FieldResult("pu_code", 12, 12, None, 12, 12, "HIGH", True)


def test_irev_has_no_typed_values() -> None:
    results = reconcile(sheet(), sheet(), None, ON_FILE)
    assert all(r.typed is None for r in results)


def test_disagreeing_reads_keep_both_values_and_no_final() -> None:
    found = by_field(reconcile(sheet(), sheet({"votes_A": 68}), TYPED, ON_FILE))
    assert found["votes_A"] == FieldResult("votes_A", 63, 68, 63, None, None, "LOW", False)


def test_words_value_is_read1_parsed_when_both_agree() -> None:
    read = sheet(words={"rejected": "eight"})
    found = by_field(reconcile(read, sheet(), TYPED, ON_FILE))
    assert found["rejected"].words == 8
