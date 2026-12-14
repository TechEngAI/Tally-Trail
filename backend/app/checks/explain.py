"""Plain-language explanations for flags (BE-13). Pure: a template per check code, no LLM text.

Wording rules (spec, Responsible AI): say "discrepancy", "does not match", "differs"; never an
accusatory word; no names, no party letters, no organisation names, no pseudonyms. Benign
causes come first in the UI, so every flag lists two to four of them.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.checks.copy_rules import Detail, Details, Finding

DIGIT_SWAP_HINT = (
    "Two digits may have been swapped when the figures were written (the gap is divisible by 9)."
)
OCR_DIGIT = "A digit misread by OCR"
ARITHMETIC_SLIP = "An arithmetic slip when the form was filled in"
TYPING_ERROR = "A typing error on the phone"

# Plain labels; party fields never name the party.
FIELD_LABELS: dict[str, str] = {
    "registered": "registered voters",
    "accredited": "accredited voters",
    "votes_A": "one party's votes",
    "votes_B": "one party's votes",
    "votes_C": "one party's votes",
    "votes_D": "one party's votes",
    "votes_E": "one party's votes",
    "rejected": "rejected votes",
    "total_valid": "total valid votes",
    "total_cast": "total votes cast",
}


@dataclass(frozen=True)
class Explanation:
    explanation: str
    benign_causes: list[str]


Template = Callable[[Details], Explanation]


def _label(details: Details) -> str:
    return FIELD_LABELS.get(str(details.get("field")), "a figure")


def _overvote(d: Details) -> Explanation:
    return Explanation(
        f"Accredited voters ({d['accredited']}) are more than the registered voters on file for "
        f"this unit ({d['registered']}). The figures do not match the register.",
        ["The register of a different unit was used", OCR_DIGIT],
    )


def _int(d: Details, key: str) -> int:
    value = d.get(key)
    return value if isinstance(value, int) else 0


def _records(value: Detail | None) -> list[dict[str, Detail]]:
    """A details list of objects (written by compare()); anything else reads as empty."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _sum_identity(d: Details) -> Explanation:
    votes_sum, rejected = _int(d, "votes_sum"), _int(d, "rejected")
    difference = _int(d, "difference")
    causes = [ARITHMETIC_SLIP, OCR_DIGIT]
    if difference % 9 == 0:
        causes.append(DIGIT_SWAP_HINT)
    return Explanation(
        f"Party votes ({votes_sum}) plus rejected votes ({rejected}) give "
        f"{votes_sum + rejected}, but accredited voters are {d['accredited']}. "
        f"The difference is {difference}.",
        causes,
    )


def _round_numbers(d: Details) -> Explanation:
    return Explanation(
        f"Every party has the same round figure ({d['value']}). "
        "Identical round figures for every party are unusual on a completed sheet.",
        ["Placeholder figures entered by mistake", "A genuine but unusual count"],
    )


def _duplicate(d: Details) -> Explanation:
    return Explanation(
        "The party votes on this sheet are identical to those on the sheet for the previous unit "
        f"in the same ward ({d['neighbour_pu_id']}).",
        ["The sheet was filled in from the wrong unit's tally", "A coincidence in small counts"],
    )


def _words_mismatch(d: Details) -> Explanation:
    return Explanation(
        f"The figure for {_label(d)} reads {d['figure']} in digits but {d['words']} in words. "
        "The two do not match.",
        ["Handwriting misread by OCR", "A slip when the form was filled in"],
    )


def _typed_vs_ocr(d: Details) -> Explanation:
    if d.get("read") is None:
        text = (
            f"The typed {_label(d)} ({d['typed']}) differs from both readings of the sheet, "
            "which also differ from each other."
        )
    else:
        text = (
            f"The typed {_label(d)} ({d['typed']}) differs from the sheet, which reads {d['read']}."
        )
    return Explanation(text, [TYPING_ERROR, "A misread by OCR"])


def _unit_code_mismatch(d: Details) -> Explanation:
    parts = []
    if d.get("on_sheet") is not None and d["on_sheet"] != d["assigned"]:
        parts.append(f"the unit code on the sheet reads {d['on_sheet']}")
    if d.get("typed") is not None and d["typed"] != d["assigned"]:
        parts.append(f"the typed unit code is {d['typed']}")
    detail = " and ".join(parts) if parts else "the unit code does not match"
    causes = ["The unit code misread by OCR", "The sheet of a different unit was photographed"]
    if d.get("typed") is not None and d["typed"] != d["assigned"]:
        causes.append(TYPING_ERROR)
    return Explanation(f"This upload is for unit {d['assigned']}, but {detail}.", causes)


def _image_reused(d: Details) -> Explanation:
    if d.get("distance") == 0:
        similarity = "The two image files are identical."
    else:
        similarity = f"The images are nearly identical (difference score {d['distance']} of 64)."
    return Explanation(
        f"This photo matches a photo uploaded for another unit ({d['other_pu_id']}). {similarity}",
        ["The same photo was sent twice by mistake", "The wrong photo was chosen on the phone"],
    )


def _party_sum_unverified(d: Details) -> Explanation:
    return Explanation(
        f"The party votes read from the sheet add up to {d['votes_sum']}, but the typed total "
        f"valid votes are {d['total_valid']}. The party figures are shown as unverified.",
        ["One party figure misread by OCR", TYPING_ERROR],
    )


def _post_freeze(d: Details) -> Explanation:
    return Explanation(
        "The uploader was assigned to this unit after the roster was frozen.",
        [
            "Emergency replacement of a sick officer",
            "A late replacement for an officer who could not attend",
        ],
    )


def _closure_disputed(d: Details) -> Explanation:
    # Never the dispute note: notes are not shown publicly.
    return Explanation(
        "An agent or observer at this unit disputed that counting had finished when the unit "
        "was closed.",
        ["The agent's copy was still being signed", "A misunderstanding about the closing time"],
    )


def _not_closed_by_officer(d: Details) -> Explanation:
    return Explanation(
        "No presiding officer marked this unit closed, so it was revealed automatically at the "
        "deadline.",
        ["The officer's phone had no network", "The officer forgot to press Close"],
    )


# How a compared field reads in a unit explanation (never a party letter).
COMPARED_LABELS: dict[str, str] = {
    "accredited": "accredited voters",
    "votes_A": "votes for one party",
    "votes_B": "votes for one party",
    "votes_C": "votes for one party",
    "votes_D": "votes for one party",
    "votes_E": "votes for one party",
    "rejected": "rejected votes",
    "total_valid": "total valid votes",
    "total_cast": "total votes cast",
}
WHO_BY_ROLE: dict[str, str] = {
    "INEC": "the INEC presiding officer",
    "PARTY": "party agents",
    "OBSERVER": "observers",
}


def _field_values(difference: dict[str, Detail]) -> str:
    """'votes for one party: INEC 163; Party 1 63' from a details difference."""
    values = "; ".join(f"{v.get('label')} {v.get('value')}" for v in _records(difference["values"]))
    return f"{COMPARED_LABELS.get(str(difference.get('field')), 'a figure')}: {values}"


def _copy_mismatch(d: Details) -> Explanation:
    found = _records(d.get("differences"))
    if len(found) == 1:
        text = f"The copies of this unit's result do not match on {_field_values(found[0])}."
    else:
        parts = " | ".join(_field_values(item) for item in found)
        text = f"The copies of this unit's result do not match on {len(found)} figures: {parts}."
    return Explanation(
        text,
        ["A copy was filled in or read incorrectly", "A late correction was made to one copy only"],
    )


def _irev_mismatch(d: Details) -> Explanation:
    parts = "; ".join(
        f"{COMPARED_LABELS.get(str(item.get('field')), 'a figure')} (INEC {item.get('inec')}, "
        f"IReV {item.get('irev')})"
        for item in _records(d.get("fields"))
    )
    return Explanation(
        f"The IReV (mock) copy differs from the INEC copy on {parts}.",
        ["The portal image was read incorrectly", "A correction was made to one copy only"],
    )


def _single_source(d: Details) -> Explanation:
    who = WHO_BY_ROLE.get(str(d.get("role")), "one side")
    return Explanation(
        f"Only {who} sent a copy of this unit's result, so there was no other copy to compare.",
        [
            "Other agents or observers were not present at this unit",
            "Other copies had not been uploaded when the unit was revealed",
        ],
    )


TEMPLATES: dict[str, Template] = {
    "OVERVOTE": _overvote,
    "SUM_IDENTITY": _sum_identity,
    "ROUND_NUMBERS": _round_numbers,
    "DUPLICATE_OF_NEIGHBOUR": _duplicate,
    "WORDS_MISMATCH": _words_mismatch,
    "TYPED_VS_OCR": _typed_vs_ocr,
    "UNIT_CODE_MISMATCH": _unit_code_mismatch,
    "IMAGE_REUSED": _image_reused,
    "PARTY_SUM_UNVERIFIED": _party_sum_unverified,
    "POST_FREEZE_ASSIGNMENT": _post_freeze,
    # Unit-level flags (BE-14)
    "CLOSURE_DISPUTED": _closure_disputed,
    "NOT_CLOSED_BY_OFFICER": _not_closed_by_officer,
    # Cross-copy flags (BE-15)
    "COPY_MISMATCH": _copy_mismatch,
    "IREV_MISMATCH": _irev_mismatch,
    "SINGLE_SOURCE": _single_source,
}


def explain(check_code: str, details: Details) -> Explanation:
    """The explanation and benign causes for a finding. Raises KeyError for an unknown code."""
    return TEMPLATES[check_code](details)


def explain_finding(finding: Finding) -> Explanation:
    return explain(finding.check_code, finding.details)
