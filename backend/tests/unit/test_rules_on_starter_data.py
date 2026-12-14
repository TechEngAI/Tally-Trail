"""BE-13 evaluation: the copy rules on the hackathon's 900 starter units.

Contexts are built straight from results_synthetic.csv and polling_units_synthetic.csv as if every
field were verified (typed totals = the CSV's own values; total_valid = sum of votes). The held-out
labels are read only here, after every rule has run, and never feed back into the rules.
"""

import csv
import uuid
from collections import Counter
from pathlib import Path

import pytest

from app.checks.copy_rules import (
    VOTE_FIELDS,
    CopyContext,
    FieldView,
    NeighbourCopy,
    duplicate_of_neighbour,
    overvote,
    round_numbers,
    run_rules,
    sum_identity,
)

# Repo root locally; "/" inside the api container, where /data is mounted.
DATA = Path(__file__).resolve().parents[2].parent / "data"
RULES = (overvote, sum_identity, round_numbers, duplicate_of_neighbour)
MATCHING_RULE = {
    "accredited_exceeds_registered": "OVERVOTE",
    "sum_mismatch": "SUM_IDENTITY",
    "digit_transposition": "SUM_IDENTITY",
    "suspicious_round_numbers": "ROUND_NUMBERS",
    "duplicated_from_previous_unit": "DUPLICATE_OF_NEIGHBOUR",
}
# Decided with the team (BE-13): DUPLICATE_OF_NEIGHBOUR compares with the previous unit in the
# same ward, as the spec says. SIM-00391 copies SIM-00390, the previous pu_id but in another LGA
# and ward, so only SUM_IDENTITY catches it. The rule is not tuned to the held-out labels.
KNOWN_RULE_MISSES = [("SIM-00391", "duplicated_from_previous_unit", ["SUM_IDENTITY"])]


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def verified(value: int, typed: bool) -> FieldView:
    return FieldView(
        read1=value,
        read2=value,
        typed=value if typed else None,
        final=value,
        confidence="HIGH",
        verified=True,
    )


def contexts() -> list[CopyContext]:
    units = {row["pu_id"]: row for row in read_csv("polling_units_synthetic.csv")}
    results = {row["pu_id"]: row for row in read_csv("results_synthetic.csv")}
    ward_of = {pu: (u["state"], u["lga"], u["ward"]) for pu, u in units.items()}
    upload_ids = {pu: uuid.uuid5(uuid.NAMESPACE_URL, pu) for pu in results}

    def votes(pu: str) -> tuple[int, int, int, int, int]:
        a, b, c, d, e = (int(results[pu][name]) for name in VOTE_FIELDS)
        return (a, b, c, d, e)

    built = []
    for pu, row in sorted(results.items()):
        previous = max(
            (other for other in units if ward_of[other] == ward_of[pu] and other < pu),
            default=None,
        )
        vote_values = votes(pu)
        rejected = int(row["rejected_votes"])
        total_valid = sum(vote_values)
        figures = {
            "registered": int(units[pu]["registered_voters"]),
            "accredited": int(row["accredited_voters"]),
            **dict(zip(VOTE_FIELDS, vote_values, strict=True)),
            "rejected": rejected,
            "total_valid": total_valid,
            "total_cast": total_valid + rejected,
        }
        fields = {
            name: verified(value, name in {"accredited", "rejected", "total_valid", "total_cast"})
            for name, value in figures.items()
        }
        fields["pu_code"] = verified(int(pu.removeprefix("SIM-")), True)
        previous_copies = (
            (NeighbourCopy(upload_ids[previous], previous, votes(previous)),)
            if previous is not None and previous in results
            else ()
        )
        built.append(
            CopyContext(
                upload_id=upload_ids[pu],
                pu_id=pu,
                ward=units[pu]["ward"],
                registered_on_file=int(units[pu]["registered_voters"]),
                fields=fields,
                previous_copies=previous_copies,
            )
        )
    return built


def label_types() -> dict[str, str | None]:
    """pu_id -> anomaly type (None for a clean unit). Read only by this evaluation."""
    rows = read_csv("anomaly_labels_HELD_OUT.csv")
    columns = [c for c in rows[0] if c != "pu_id"]
    type_column = next(c for c in columns if any(r[c] in MATCHING_RULE for r in rows))
    return {r["pu_id"]: (r[type_column] if r[type_column] in MATCHING_RULE else None) for r in rows}


@pytest.mark.slow
def test_rules_on_starter_data() -> None:
    fired: dict[str, set[str]] = {}
    for ctx in contexts():
        fired[ctx.pu_id] = {f.check_code for f in run_rules(ctx, RULES) if f.pu_id == ctx.pu_id}

    # Only now, after the rules have run, read the held-out answer key.
    labels = label_types()
    assert set(labels) == set(fired)
    labelled = {pu for pu, kind in labels.items() if kind is not None}
    clean = set(labels) - labelled

    confusion = Counter(
        ("labelled" if pu in labelled else "clean", "flagged" if fired[pu] else "not flagged")
        for pu in labels
    )
    by_type: dict[str, Counter[str]] = {}
    for pu in sorted(labelled):
        kind = labels[pu]
        assert kind is not None
        by_type.setdefault(kind, Counter()).update(fired[pu] or {"(none)"})
    print("\nStarter-data confusion table (unit level):")
    print(f"{'':10} {'flagged':>8} {'not flagged':>12}")
    for truth in ("labelled", "clean"):
        print(
            f"{truth:10} {confusion[(truth, 'flagged')]:>8} {confusion[(truth, 'not flagged')]:>12}"
        )
    for kind, codes in sorted(by_type.items()):
        print(f"  {kind}: {dict(sorted(codes.items()))}")

    assert len(labelled) == 42
    assert len(clean) == 858
    assert [pu for pu in sorted(labelled) if not fired[pu]] == []
    assert [pu for pu in sorted(clean) if fired[pu]] == []
    misses = [
        (pu, labels[pu], sorted(fired[pu]))
        for pu in sorted(labelled)
        if MATCHING_RULE[labels[pu] or ""] not in fired[pu]
    ]
    assert misses == KNOWN_RULE_MISSES
