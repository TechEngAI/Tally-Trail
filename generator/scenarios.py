"""Copies, per-copy overrides and the demo scenarios.

Copy labels: INEC, PARTY_A..PARTY_E, OBSERVER, IREV (the mock IReV image of the INEC copy).

An override maps a field to:
- an absolute integer, "+n" / "-n" (relative), or "swap_digits" (swap the last two digits);
and may also contain:
- "words_mismatch": "<field>"  - the words for that field disagree with its figure on purpose;
- "reuse_image_of": "<pu_id>"  - this copy is a byte copy of the same copy type for another unit;
- "note": "..."                - scenario note (no image change).
Words always match the overridden figure unless words_mismatch says otherwise.
Overrides change only the fields they name: totals are not recomputed, so a consistent forgery
must list its total changes too (see scenarios/demo.json).
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from generator.data import NUMERIC_FIELDS
from generator.words import to_words_upper

COPIES = ("INEC", "PARTY_A", "PARTY_B", "PARTY_C", "PARTY_D", "PARTY_E", "OBSERVER", "IREV")
SPECIAL_KEYS = frozenset({"words_mismatch", "reuse_image_of", "note"})
WORDS_MISMATCH_OFFSET = 10


def source_role(copy: str) -> str:
    """INEC, PARTY, OBSERVER or IREV_MOCK, as the backend's source_role enum."""
    if copy == "IREV":
        return "IREV_MOCK"
    return "PARTY" if copy.startswith("PARTY_") else copy


@dataclass(frozen=True)
class Scenario:
    scenario: str
    pu_id: str
    copies: dict[str, dict[str, Any]]
    note: str | None = None


@dataclass
class Sheet:
    """What one image shows, and why."""

    fields: dict[str, int | str]
    words: dict[str, str]
    injected: dict[str, Any] | None = None
    scenario: str | None = None
    reuse_image_of: str | None = None
    notes: list[str] = field(default_factory=list)


def apply_value(current: int, override: int | str) -> int:
    """Absolute value, "+n"/"-n", or "swap_digits". Raises ValueError for anything else."""
    if isinstance(override, int):
        return override
    if override == "swap_digits":
        digits = str(current)
        if len(digits) < 2:
            raise ValueError("swap_digits needs at least two digits")
        return int(digits[:-2] + digits[-1] + digits[-2])
    if override[:1] in "+-" and override[1:].isdigit():
        return current + int(override)
    raise ValueError(f"unsupported override {override!r}")


def build_sheet(base: Mapping[str, int | str], override: Mapping[str, Any] | None) -> Sheet:
    """Apply one copy's override to the unit's base fields."""
    fields: dict[str, int | str] = dict(base)
    if override:
        for key, value in override.items():
            if key in SPECIAL_KEYS:
                continue
            if key not in NUMERIC_FIELDS:
                raise ValueError(f"unknown field {key!r} in override")
            fields[key] = apply_value(int(fields[key]), value)
    words = {name: to_words_upper(int(fields[name])) for name in NUMERIC_FIELDS}
    sheet = Sheet(fields=fields, words=words, injected=dict(override) if override else None)
    if override and "words_mismatch" in override:
        target = str(override["words_mismatch"])
        words[target] = to_words_upper(int(fields[target]) + WORDS_MISMATCH_OFFSET)
    if override and "reuse_image_of" in override:
        sheet.reuse_image_of = str(override["reuse_image_of"])
    return sheet


def load_scenarios(path: Path) -> list[Scenario]:
    data = json.loads(path.read_text(encoding="utf-8"))
    scenarios = [
        Scenario(
            scenario=entry["scenario"],
            pu_id=entry["pu_id"],
            copies={copy: dict(value) for copy, value in entry.get("copies", {}).items()},
            note=entry.get("note"),
        )
        for entry in data["scenarios"]
    ]
    for scenario in scenarios:
        unknown = set(scenario.copies) - set(COPIES)
        if unknown:
            raise ValueError(f"{scenario.scenario}: unknown copies {sorted(unknown)}")
    return scenarios


def resolve_scenario_path(value: str) -> Path:
    """A path as given, else relative to the generator package (so scenarios/demo.json works)."""
    path = Path(value)
    if path.exists():
        return path
    candidate = Path(__file__).resolve().parent / value
    return candidate if candidate.exists() else path
