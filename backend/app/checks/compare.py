"""Cross-copy comparison (BE-15). Pure: copies in, comparison out.

Only verified final values take part. Two copies agree if every field verified in both has the
same value and they share at least one verified field.

Agreeing group: among INEC, PARTY and OBSERVER copies (the mock IReV copy is INEC's own feed,
not an independent witness), the set of pairwise-agreeing copies with the most distinct roles,
then the most copies, then the one holding the earliest received copy (decided with the team:
witness count measures sides that agree, so roles rank first).
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from app.checks.copy_rules import Detail, Details
from app.db.enums import FlagSeverity

Role = Literal["INEC", "PARTY", "OBSERVER", "IREV_MOCK"]

COMPARED_FIELDS: tuple[str, ...] = (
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
WITNESS_ROLES: tuple[Role, ...] = ("INEC", "PARTY", "OBSERVER")
ROLE_ORDER: dict[str, int] = {"INEC": 0, "PARTY": 1, "OBSERVER": 2, "IREV_MOCK": 3}
LABEL_STEM: dict[str, str] = {
    "INEC": "INEC",
    "PARTY": "Party",
    "OBSERVER": "Observer",
    "IREV_MOCK": "IReV (mock)",
}


@dataclass(frozen=True)
class Copy:
    upload_id: uuid.UUID
    role: Role
    org_id: uuid.UUID | None
    received_at: datetime
    is_late: bool
    values: dict[str, int]  # verified finals only


@dataclass(frozen=True)
class LabelledValue:
    label: str
    value: int


@dataclass(frozen=True)
class Difference:
    field: str
    values: tuple[LabelledValue, ...]

    def as_dict(self) -> dict[str, Detail]:
        values: list[Detail] = [{"label": v.label, "value": v.value} for v in self.values]
        return {"field": self.field, "values": values}


@dataclass(frozen=True)
class IrevField:
    field: str
    inec: int
    irev: int


@dataclass(frozen=True)
class Comparison:
    labels: dict[uuid.UUID, str]
    differences: tuple[Difference, ...]  # all copies, IReV included (the public report)
    copy_differences: tuple[Difference, ...]  # INEC, PARTY and OBSERVER copies only
    irev_differences: tuple[IrevField, ...]
    agreeing: tuple[uuid.UUID, ...]
    witness_count: int
    agreeing_roles: tuple[str, ...]
    roles_present: frozenset[str] = field(default_factory=frozenset)


def _received_key(copy: Copy) -> tuple[datetime, str]:
    return (copy.received_at, str(copy.upload_id))


def ordered(copies: Iterable[Copy]) -> list[Copy]:
    """Label order: INEC, parties, observers, IReV; each in order of receipt."""
    return sorted(copies, key=lambda c: (ROLE_ORDER[c.role], *_received_key(c)))


def label_copies(copies: Iterable[Copy]) -> dict[uuid.UUID, str]:
    """INEC, INEC 2; Party 1, Party 2; Observer 1; IReV (mock). Never letters or org names."""
    labels: dict[uuid.UUID, str] = {}
    seen: dict[str, int] = {}
    for copy in ordered(copies):
        n = seen[copy.role] = seen.get(copy.role, 0) + 1
        stem = LABEL_STEM[copy.role]
        if copy.role in ("INEC", "IREV_MOCK"):
            labels[copy.upload_id] = stem if n == 1 else f"{stem} {n}"
        else:
            labels[copy.upload_id] = f"{stem} {n}"
    return labels


def agree(a: Copy, b: Copy) -> bool:
    shared = [name for name in COMPARED_FIELDS if name in a.values and name in b.values]
    return bool(shared) and all(a.values[name] == b.values[name] for name in shared)


def differences(copies: Sequence[Copy], labels: dict[uuid.UUID, str]) -> tuple[Difference, ...]:
    """Fields with two or more distinct verified values, every holder listed in label order."""
    found = []
    in_order = ordered(copies)
    for name in COMPARED_FIELDS:
        holders = [c for c in in_order if name in c.values]
        if len({c.values[name] for c in holders}) >= 2:
            values = tuple(LabelledValue(labels[c.upload_id], c.values[name]) for c in holders)
            found.append(Difference(name, values))
    return tuple(found)


def _maximal_cliques(copies: list[Copy]) -> list[list[Copy]]:
    """Every maximal set of pairwise-agreeing copies (Bron-Kerbosch; a unit has few copies)."""
    index = range(len(copies))
    neighbours = {i: {j for j in index if j != i and agree(copies[i], copies[j])} for i in index}
    cliques: list[list[Copy]] = []

    def expand(chosen: set[int], candidates: set[int], excluded: set[int]) -> None:
        if not candidates and not excluded:
            cliques.append([copies[i] for i in sorted(chosen)])
            return
        for i in sorted(candidates):
            expand(chosen | {i}, candidates & neighbours[i], excluded & neighbours[i])
            candidates = candidates - {i}
            excluded = excluded | {i}

    expand(set(), set(index), set())
    return cliques


def agreeing_group(copies: Sequence[Copy]) -> list[Copy]:
    """Most distinct roles, then most copies, then the group with the earliest received copy."""
    witnesses = [c for c in copies if c.role != "IREV_MOCK"]
    if not witnesses:
        return []

    def rank(group: list[Copy]) -> tuple[int, int, tuple[datetime, str]]:
        earliest = min(_received_key(c) for c in group)
        # Python sorts ascending: negate counts, keep the earliest time as is.
        return (-len({c.role for c in group}), -len(group), earliest)

    return min(_maximal_cliques(witnesses), key=rank)


def irev_differences(copies: Sequence[Copy]) -> tuple[IrevField, ...]:
    """Fields verified in both the first INEC copy and the first IReV copy that differ."""
    inec = [c for c in ordered(copies) if c.role == "INEC"]
    irev = [c for c in ordered(copies) if c.role == "IREV_MOCK"]
    if not inec or not irev:
        return ()
    a, b = inec[0], irev[0]
    return tuple(
        IrevField(name, a.values[name], b.values[name])
        for name in COMPARED_FIELDS
        if name in a.values and name in b.values and a.values[name] != b.values[name]
    )


def compare(copies: Sequence[Copy]) -> Comparison:
    """Compare a revealed unit's extracted copies. Never raises for well-formed copies."""
    labels = label_copies(copies)
    group = agreeing_group(copies)
    witnesses = [c for c in copies if c.role != "IREV_MOCK"]
    roles = sorted({c.role for c in group}, key=lambda r: ROLE_ORDER[r])
    return Comparison(
        labels=labels,
        differences=differences(copies, labels),
        copy_differences=differences(witnesses, labels),
        irev_differences=irev_differences(copies),
        agreeing=tuple(c.upload_id for c in ordered(group)),
        witness_count=len(roles),
        agreeing_roles=tuple(roles),  # role order INEC, PARTY, OBSERVER (contract §10)
        roles_present=frozenset(c.role for c in witnesses),
    )


UnitFinding = tuple[str, FlagSeverity, Details]


def unit_findings(comparison: Comparison) -> list[UnitFinding]:
    """The unit-level flags a comparison calls for: (check_code, severity, details).

    COPY_MISMATCH: any difference among INEC, PARTY and OBSERVER copies (labels and values only).
    IREV_MISMATCH: the IReV copy differs from the INEC copy on a field verified in both.
    SINGLE_SOURCE: exactly one witness role among the extracted copies.
    """
    found: list[UnitFinding] = []
    if comparison.copy_differences:
        details: Details = {"differences": [d.as_dict() for d in comparison.copy_differences]}
        found.append(("COPY_MISMATCH", FlagSeverity.HIGH, details))
    if comparison.irev_differences:
        fields: list[Detail] = [
            {"field": f.field, "inec": f.inec, "irev": f.irev} for f in comparison.irev_differences
        ]
        found.append(("IREV_MISMATCH", FlagSeverity.HIGH, {"fields": fields}))
    if len(comparison.roles_present) == 1:
        (role,) = comparison.roles_present
        found.append(("SINGLE_SOURCE", FlagSeverity.INFO, {"role": role}))
    return found
