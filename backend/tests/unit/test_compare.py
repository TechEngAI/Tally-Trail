"""BE-15: cross-copy comparison, labels, witness count, unit flags and status (pure)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.checks.compare import (
    Copy,
    Role,
    agree,
    agreeing_group,
    compare,
    label_copies,
    unit_findings,
)
from app.checks.explain import explain
from app.checks.status import unit_status
from app.db.enums import FlagSeverity

T0 = datetime(2026, 12, 14, 13, 40, tzinfo=UTC)  # a fixed instant: only the order matters
SHEET = {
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


def copy(role: Role, minute: int = 0, late: bool = False, **values: int) -> Copy:
    figures = dict(SHEET)
    figures.update(values)
    return Copy(
        upload_id=uuid.uuid4(),
        role=role,
        org_id=uuid.uuid4(),
        received_at=T0 + timedelta(minutes=minute),
        is_late=late,
        values=figures,
    )


def partial(role: Role, minute: int = 0, **values: int) -> Copy:
    """A copy with only the given fields verified."""
    return Copy(uuid.uuid4(), role, uuid.uuid4(), T0 + timedelta(minutes=minute), False, values)


def status_of(copies: list[Copy]) -> tuple[str, int, tuple[str, ...], list[str]]:
    result = compare(copies)
    findings = unit_findings(result)
    high = sum(1 for _, severity, _ in findings if severity == FlagSeverity.HIGH)
    status = unit_status(True, high, result.roles_present, set(result.agreeing_roles))
    return status, result.witness_count, result.agreeing_roles, [code for code, _, _ in findings]


# --- agreement -----------------------------------------------------------------------------------


def test_agreement_uses_fields_verified_in_both() -> None:
    full = copy("INEC")
    assert agree(full, partial("PARTY", votes_A=63))  # one shared field, same value
    assert agree(partial("PARTY", votes_A=63), partial("OBSERVER", votes_A=63, rejected=9))
    assert not agree(full, partial("PARTY", votes_A=64))
    assert not agree(full, partial("PARTY"))  # nothing verified: shares no field
    assert not agree(partial("PARTY", votes_A=63), partial("OBSERVER", rejected=8))


def test_unverified_fields_do_not_create_differences() -> None:
    result = compare([copy("INEC"), partial("PARTY", 1, votes_A=63), partial("OBSERVER", 2)])
    assert result.differences == ()
    assert result.witness_count == 2  # the observer copy has nothing verified to agree on


def test_pu_code_and_registered_are_not_compared() -> None:
    a, b = copy("INEC"), copy("PARTY", 1)
    a.values["registered"], b.values["registered"] = 500, 501
    assert compare([a, b]).differences == ()


# --- labels --------------------------------------------------------------------------------------


def test_labels_by_role_and_receipt_order_without_letters() -> None:
    later_party, early_party = copy("PARTY", 5), copy("PARTY", 1)
    inec, inec_2 = copy("INEC", 2), copy("INEC", 9)
    observer, irev = copy("OBSERVER", 0), copy("IREV_MOCK", 3)
    labels = label_copies([later_party, irev, inec_2, observer, early_party, inec])
    assert labels == {
        inec.upload_id: "INEC",
        inec_2.upload_id: "INEC 2",
        early_party.upload_id: "Party 1",
        later_party.upload_id: "Party 2",
        observer.upload_id: "Observer 1",
        irev.upload_id: "IReV (mock)",
    }
    for label in labels.values():
        assert not any(f"Party {letter}" in label for letter in "ABCDE")


# --- differences ---------------------------------------------------------------------------------


def test_differences_list_every_verified_holder_in_label_order() -> None:
    inec = copy("INEC", 3, votes_A=163)
    party = copy("PARTY", 1)
    observer = copy("OBSERVER", 2)
    unverified = partial("PARTY", 4, rejected=8)  # votes_A not verified: not listed
    result = compare([observer, unverified, party, inec])
    assert [d.as_dict() for d in result.differences] == [
        {
            "field": "votes_A",
            "values": [
                {"label": "INEC", "value": 163},
                {"label": "Party 1", "value": 63},
                {"label": "Observer 1", "value": 63},
            ],
        }
    ]


def test_differences_follow_field_order() -> None:
    result = compare([copy("INEC", total_cast=301, accredited=301), copy("PARTY", 1)])
    assert [d.field for d in result.differences] == ["accredited", "total_cast"]


# --- witnesses -----------------------------------------------------------------------------------


def test_irev_is_not_a_witness() -> None:
    result = compare([copy("INEC"), copy("IREV_MOCK", 1)])
    assert (result.witness_count, result.agreeing_roles) == (1, ("INEC",))
    assert result.roles_present == {"INEC"}


def test_tie_break_most_roles_first() -> None:
    parties = [copy("PARTY", m, votes_A=10) for m in (1, 2, 3)]
    inec, observer = copy("INEC", 0), copy("OBSERVER", 4)
    group = agreeing_group([*parties, inec, observer])
    assert {c.upload_id for c in group} == {inec.upload_id, observer.upload_id}


def test_tie_break_then_most_copies() -> None:
    inec, p1, p2 = copy("INEC", 5), copy("PARTY", 6), copy("PARTY", 7)
    inec_2, p3 = copy("INEC", 0, votes_B=1), copy("PARTY", 1, votes_B=1)
    group = agreeing_group([inec, p1, p2, inec_2, p3])
    assert {c.upload_id for c in group} == {inec.upload_id, p1.upload_id, p2.upload_id}


def test_tie_break_then_earliest_received_copy() -> None:
    late_inec, late_party = copy("INEC", 5), copy("PARTY", 6)
    early_inec, early_party = copy("INEC", 0, votes_B=1), copy("PARTY", 9, votes_B=1)
    group = agreeing_group([late_inec, late_party, early_inec, early_party])
    assert {c.upload_id for c in group} == {early_inec.upload_id, early_party.upload_id}


def test_no_witness_copies() -> None:
    result = compare([copy("IREV_MOCK")])
    assert (result.witness_count, result.agreeing_roles, result.agreeing) == (0, (), ())


# --- status --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((False, 3, {"INEC"}, set()), "OPEN"),
        ((True, 1, {"INEC", "PARTY", "OBSERVER"}, {"INEC", "PARTY", "OBSERVER"}), "DISCREPANCY"),
        ((True, 0, {"PARTY"}, {"PARTY"}), "SINGLE_SOURCE"),
        ((True, 0, set(), set()), "SINGLE_SOURCE"),
        ((True, 0, {"INEC", "OBSERVER"}, {"INEC", "OBSERVER"}), "CONSISTENT_OBSERVED"),
        ((True, 0, {"INEC", "PARTY"}, {"INEC", "PARTY"}), "CONSISTENT_NOT_OBSERVED"),
        ((True, 0, {"INEC", "PARTY", "OBSERVER"}, {"INEC", "PARTY"}), "CONSISTENT_NOT_OBSERVED"),
    ],
    ids=[
        "not_revealed",
        "high_flag",
        "one_role",
        "no_roles",
        "observer_agrees",
        "no_observer",
        "observer_outside_group",
    ],
)
def test_every_status_branch(args: tuple[Any, ...], expected: str) -> None:
    assert unit_status(*args) == expected


# --- demo scenarios (spec: Business logic -> Demo scenarios) -------------------------------------


def test_scenario_consistent_with_observer() -> None:
    copies = [copy("INEC"), copy("PARTY", 1), copy("PARTY", 2), copy("OBSERVER", 3)]
    status, witnesses, roles, codes = status_of(copies)
    assert (status, witnesses, roles, codes) == (
        "CONSISTENT_OBSERVED",
        3,
        ("INEC", "PARTY", "OBSERVER"),
        [],
    )


def test_scenario_inec_differs_from_both_parties() -> None:
    copies = [copy("INEC", votes_A=163), copy("PARTY", 1), copy("PARTY", 2), copy("OBSERVER", 3)]
    status, witnesses, roles, codes = status_of(copies)
    assert (status, witnesses, roles, codes) == (
        "DISCREPANCY",
        2,
        ("PARTY", "OBSERVER"),
        ["COPY_MISMATCH"],
    )
    [(_, _, details)] = unit_findings(compare(copies))
    assert explain("COPY_MISMATCH", details).explanation == (
        "The copies of this unit's result do not match on votes for one party: "
        "INEC 163; Party 1 63; Party 2 63; Observer 1 63."
    )


def test_scenario_inec_and_party_agree_observer_differs() -> None:
    copies = [copy("INEC"), copy("PARTY", 1), copy("PARTY", 2), copy("OBSERVER", 3, votes_C=96)]
    status, witnesses, roles, codes = status_of(copies)
    assert (status, witnesses, roles, codes) == (
        "DISCREPANCY",
        2,
        ("INEC", "PARTY"),
        ["COPY_MISMATCH"],
    )


def test_scenario_irev_differs_from_inec() -> None:
    copies = [copy("INEC"), copy("PARTY", 1), copy("IREV_MOCK", 2, votes_D=80)]
    status, witnesses, roles, codes = status_of(copies)
    assert (status, codes) == ("DISCREPANCY", ["IREV_MISMATCH"])
    assert (witnesses, roles) == (2, ("INEC", "PARTY"))
    [(_, _, details)] = unit_findings(compare(copies))
    assert details == {"fields": [{"field": "votes_D", "inec": 30, "irev": 80}]}


def test_scenario_single_source() -> None:
    status, witnesses, roles, codes = status_of([copy("INEC")])
    assert (status, witnesses, roles, codes) == ("SINGLE_SOURCE", 1, ("INEC",), ["SINGLE_SOURCE"])
    [(_, severity, details)] = unit_findings(compare([copy("PARTY"), copy("PARTY", 1)]))
    assert (severity, details) == (FlagSeverity.INFO, {"role": "PARTY"})


def test_irev_only_difference_is_not_a_copy_mismatch() -> None:
    result = compare([copy("INEC"), copy("PARTY", 1), copy("IREV_MOCK", 2, rejected=9)])
    assert result.copy_differences == ()
    assert [d.field for d in result.differences] == ["rejected"]  # still shown in the report
