"""BE-13: per-copy rules, table-driven (fires / does not fire / skipped when unverified)."""

import uuid
from dataclasses import replace
from typing import Any

import pytest

from app.checks.copy_rules import (
    RULES,
    CopyContext,
    FieldView,
    Finding,
    NeighbourCopy,
    OtherImage,
    Rule,
    duplicate_of_neighbour,
    image_reused,
    overvote,
    party_sum_unverified,
    phash_distance,
    post_freeze_assignment,
    round_numbers,
    run_rules,
    sum_identity,
    typed_vs_ocr,
    unit_code_mismatch,
    words_mismatch,
)
from app.db.enums import FlagSeverity

UPLOAD = uuid.UUID("00000000-0000-4000-8000-000000000001")
PU = "SIM-00012"
TYPED = ("pu_code", "accredited", "total_valid", "rejected", "total_cast")
CLEAN: dict[str, int] = {
    "pu_code": 12,
    "registered": 500,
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
PHASH = "f0f0f0f0f0f0f0f0"


def verified(value: int | None, typed: bool = False) -> FieldView:
    return FieldView(
        read1=value,
        read2=value,
        words=None,
        typed=value if typed else None,
        final=value,
        confidence="HIGH",
        verified=True,
    )


def unverified(value: int | None, typed: bool = False) -> FieldView:
    """Reads agree but no human anchor: final is None."""
    return replace(verified(value, typed), final=None, verified=False)


def ctx(overrides: dict[str, int] | None = None, **kw: Any) -> CopyContext:
    """A clean, fully verified copy; `overrides` change both the reads and the final value."""
    values = {**CLEAN, **(overrides or {})}
    fields = {name: verified(v, name in TYPED) for name, v in values.items()}
    fields.update(kw.pop("fields", {}))
    base: dict[str, Any] = {
        "upload_id": UPLOAD,
        "pu_id": PU,
        "ward": "Benue L1-W1",
        "registered_on_file": 500,
        "fields": fields,
        "image_sha256": "a" * 64,
        "image_phash": PHASH,
    }
    base.update(kw)
    return CopyContext(**base)


def view(name: str, **kw: Any) -> dict[str, FieldView]:
    """One field with explicit FieldView values."""
    return {name: FieldView(**kw)}


VOTES = (63, 71, 69, 30, 59)
OTHER = uuid.UUID("00000000-0000-4000-8000-0000000000aa")
ROUND = {f"votes_{p}": 100 for p in "ABCDE"} | {"accredited": 508, "total_valid": 500}

# (rule, context, expected details on the checked upload, or None when it must not fire)
CASES: list[tuple[str, Rule, CopyContext, dict[str, Any] | None]] = [
    # OVERVOTE
    ("overvote_fires", overvote, ctx({"accredited": 501}), {"accredited": 501, "registered": 500}),
    ("overvote_equal_is_fine", overvote, ctx({"accredited": 500}), None),
    (
        "overvote_skipped_unverified",
        overvote,
        ctx(fields={"accredited": unverified(900, True)}),
        None,
    ),
    # SUM_IDENTITY
    (
        "sum_identity_fires",
        sum_identity,
        ctx({"accredited": 488, "rejected": 3}, fields={}),
        {"votes_sum": 292, "rejected": 3, "accredited": 488, "difference": 193},
    ),
    ("sum_identity_clean", sum_identity, ctx(), None),
    (
        "sum_identity_skipped_unverified_vote",
        sum_identity,
        ctx({"accredited": 999}, fields={"votes_C": unverified(69)}),
        None,
    ),
    # ROUND_NUMBERS
    ("round_numbers_fires", round_numbers, ctx(ROUND), {"value": 100}),
    (
        "round_numbers_not_divisible_by_10",
        round_numbers,
        ctx({f"votes_{p}": 55 for p in "ABCDE"}),
        None,
    ),
    ("round_numbers_zero", round_numbers, ctx({f"votes_{p}": 0 for p in "ABCDE"}), None),
    ("round_numbers_not_all_equal", round_numbers, ctx(ROUND | {"votes_E": 90}), None),
    (
        "round_numbers_skipped_unverified",
        round_numbers,
        ctx(ROUND, fields={"votes_A": unverified(100)}),
        None,
    ),
    # DUPLICATE_OF_NEIGHBOUR
    (
        "duplicate_fires_on_previous",
        duplicate_of_neighbour,
        ctx(previous_copies=(NeighbourCopy(OTHER, "SIM-00011", VOTES),)),
        {"neighbour_pu_id": "SIM-00011"},
    ),
    (
        "duplicate_different_votes",
        duplicate_of_neighbour,
        ctx(previous_copies=(NeighbourCopy(OTHER, "SIM-00011", (63, 71, 69, 30, 58)),)),
        None,
    ),
    (
        "duplicate_skipped_unverified",
        duplicate_of_neighbour,
        ctx(
            previous_copies=(NeighbourCopy(OTHER, "SIM-00011", VOTES),),
            fields={"votes_A": unverified(63)},
        ),
        None,
    ),
    # WORDS_MISMATCH
    (
        "words_mismatch_fires",
        words_mismatch,
        ctx(fields=view("votes_B", read1=71, read2=71, words=17, final=None)),
        {"field": "votes_B", "figure": 71, "words": 17},
    ),
    (
        "words_match",
        words_mismatch,
        ctx(fields=view("votes_B", read1=71, read2=71, words=71, final=71, verified=True)),
        None,
    ),
    (
        "words_skipped_when_reads_disagree",
        words_mismatch,
        ctx(fields=view("votes_B", read1=71, read2=77, words=17)),
        None,
    ),
    # TYPED_VS_OCR
    (
        "typed_vs_ocr_fires_reads_agree",
        typed_vs_ocr,
        ctx(fields=view("accredited", read1=310, read2=310, typed=300)),
        {"field": "accredited", "typed": 300, "read": 310},
    ),
    (
        "typed_vs_ocr_fires_reads_disagree",
        typed_vs_ocr,
        ctx(fields=view("rejected", read1=6, read2=9, typed=8)),
        {"field": "rejected", "typed": 8, "read": None},
    ),
    (
        "typed_vs_ocr_one_read_matches",
        typed_vs_ocr,
        ctx(fields=view("accredited", read1=300, read2=310, typed=300)),
        None,
    ),
    (
        "typed_vs_ocr_skipped_missing_read",
        typed_vs_ocr,
        ctx(fields=view("accredited", read1=310, read2=None, typed=300)),
        None,
    ),
    # UNIT_CODE_MISMATCH
    (
        "unit_code_on_sheet_differs",
        unit_code_mismatch,
        ctx(fields=view("pu_code", read1=13, read2=13, typed=12)),
        {"assigned": PU, "on_sheet": "SIM-00013", "typed": "SIM-00012"},
    ),
    (
        "unit_code_typed_differs",
        unit_code_mismatch,
        ctx(fields=view("pu_code", read1=12, read2=12, typed=21)),
        {"assigned": PU, "on_sheet": "SIM-00012", "typed": "SIM-00021"},
    ),
    ("unit_code_matches", unit_code_mismatch, ctx(), None),
    (
        "unit_code_skipped_reads_disagree",
        unit_code_mismatch,
        ctx(fields=view("pu_code", read1=13, read2=31, typed=12)),
        None,
    ),
    # IMAGE_REUSED
    (
        "image_reused_same_bytes",
        image_reused,
        ctx(other_images=(OtherImage(OTHER, "SIM-00500", "a" * 64, "0" * 16),)),
        {"other_pu_id": "SIM-00500", "distance": 0},
    ),
    (
        "image_reused_phash_within_6",
        image_reused,
        ctx(other_images=(OtherImage(OTHER, "SIM-00500", "b" * 64, "f0f0f0f0f0f0f03f"),)),
        {"other_pu_id": "SIM-00500", "distance": 6},
    ),
    (
        "image_reused_phash_7_apart",
        image_reused,
        ctx(other_images=(OtherImage(OTHER, "SIM-00500", "b" * 64, "f0f0f0f0f0f0f01f"),)),
        None,
    ),
    (
        "image_reused_same_unit_ignored",
        image_reused,
        ctx(other_images=(OtherImage(OTHER, PU, "b" * 64, PHASH),)),
        None,
    ),
    # PARTY_SUM_UNVERIFIED
    (
        "party_sum_unverified_fires",
        party_sum_unverified,
        ctx(fields={"total_valid": FieldView(read1=292, read2=292, typed=290)}),
        {"votes_sum": 292, "total_valid": 290},
    ),
    ("party_sum_matches", party_sum_unverified, ctx(), None),
    (
        "party_sum_skipped_reads_disagree",
        party_sum_unverified,
        ctx(
            fields={
                "votes_A": FieldView(read1=63, read2=64),
                "total_valid": FieldView(typed=290),
            }
        ),
        None,
    ),
    (
        "party_sum_skipped_no_typed_total",
        party_sum_unverified,
        ctx(fields={"total_valid": FieldView(read1=290, read2=290)}),
        None,
    ),
    # POST_FREEZE_ASSIGNMENT
    ("post_freeze_fires", post_freeze_assignment, ctx(is_post_freeze=True), {}),
    ("post_freeze_not", post_freeze_assignment, ctx(), None),
]


@pytest.mark.parametrize(
    ("rule", "context", "expected"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_rule_table(rule: Rule, context: CopyContext, expected: dict[str, Any] | None) -> None:
    here = [f for f in rule(context) if f.upload_id == context.upload_id]
    if expected is None:
        assert here == []
    else:
        assert len(here) == 1
        assert here[0].details == expected
        assert here[0].check_code == rule.CODE
        assert here[0].severity == rule.SEVERITY
        assert here[0].rule_version == "1.0.0"
        assert here[0].pu_id == PU


def test_every_rule_has_a_table_case() -> None:
    covered = {case[1].CODE for case in CASES}
    assert covered == {r.CODE for r in RULES}


def test_rule_metadata() -> None:
    severities = {r.CODE: r.SEVERITY for r in RULES}
    assert severities == {
        "OVERVOTE": FlagSeverity.HIGH,
        "SUM_IDENTITY": FlagSeverity.HIGH,
        "ROUND_NUMBERS": FlagSeverity.MEDIUM,
        "DUPLICATE_OF_NEIGHBOUR": FlagSeverity.MEDIUM,
        "WORDS_MISMATCH": FlagSeverity.MEDIUM,
        "TYPED_VS_OCR": FlagSeverity.MEDIUM,
        "UNIT_CODE_MISMATCH": FlagSeverity.HIGH,
        "IMAGE_REUSED": FlagSeverity.HIGH,
        "PARTY_SUM_UNVERIFIED": FlagSeverity.LOW,
        "POST_FREEZE_ASSIGNMENT": FlagSeverity.INFO,
    }
    assert all(r.VERSION == "1.0.0" for r in RULES)


def test_duplicate_flags_the_next_unit_when_checked_from_the_earlier_one() -> None:
    next_upload = uuid.uuid4()
    findings = duplicate_of_neighbour(
        ctx(next_copies=(NeighbourCopy(next_upload, "SIM-00013", VOTES),))
    )
    assert findings == [
        Finding(
            "DUPLICATE_OF_NEIGHBOUR",
            "1.0.0",
            FlagSeverity.MEDIUM,
            next_upload,
            "SIM-00013",
            {"neighbour_pu_id": PU},
        )
    ]


def test_image_reused_flags_both_uploads() -> None:
    findings = image_reused(ctx(other_images=(OtherImage(OTHER, "SIM-00500", "a" * 64, PHASH),)))
    assert {(f.upload_id, f.pu_id) for f in findings} == {(UPLOAD, PU), (OTHER, "SIM-00500")}
    other = next(f for f in findings if f.upload_id == OTHER)
    assert other.details == {"other_pu_id": PU, "distance": 0}


def test_image_reused_picks_the_closest_match_for_the_checked_upload() -> None:
    far, near = uuid.uuid4(), uuid.uuid4()
    findings = image_reused(
        ctx(
            other_images=(
                OtherImage(far, "SIM-00100", "b" * 64, "f0f0f0f0f0f0f0f3"),
                OtherImage(near, "SIM-00200", "c" * 64, "f0f0f0f0f0f0f0f1"),
            )
        )
    )
    here = [f for f in findings if f.upload_id == UPLOAD]
    assert here[0].details == {"other_pu_id": "SIM-00200", "distance": 1}
    assert len(findings) == 3


def test_phash_distance() -> None:
    assert phash_distance("0" * 16, "f" * 16) == 64
    assert phash_distance("0" * 16, "0" * 15 + "3") == 2
    assert phash_distance("zz", "00") is None


def test_run_rules_clean_copy_has_no_findings() -> None:
    assert run_rules(ctx()) == []


def test_run_rules_keeps_one_finding_per_upload_and_code() -> None:
    twice = (
        NeighbourCopy(uuid.uuid4(), "SIM-00011", VOTES),
        NeighbourCopy(uuid.uuid4(), "SIM-00011", VOTES),
    )
    findings = run_rules(ctx(previous_copies=twice))
    assert [f.check_code for f in findings] == ["DUPLICATE_OF_NEIGHBOUR"]
