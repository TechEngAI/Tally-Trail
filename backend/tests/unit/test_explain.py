"""BE-13: the explainer templates (wording rules, digit-swap hint, contract example)."""

import re
from typing import Any

import pytest

from app.checks.copy_rules import RULES
from app.checks.explain import DIGIT_SWAP_HINT, TEMPLATES, explain

BANNED = (
    "fraud",
    "fraudulent",
    "rig",
    "rigged",
    "rigging",
    "cheat",
    "manipulate",
    "manipulated",
    "steal",
    "stolen",
    "criminal",
    "corrupt",
    "fake",
)

# Several detail sets per code so every template branch is rendered.
SAMPLES: dict[str, list[dict[str, Any]]] = {
    "OVERVOTE": [{"accredited": 1501, "registered": 1279}],
    "SUM_IDENTITY": [
        {"votes_sum": 696, "rejected": 3, "accredited": 488, "difference": 211},
        {"votes_sum": 300, "rejected": 10, "accredited": 319, "difference": 9},
    ],
    "ROUND_NUMBERS": [{"value": 100}],
    "DUPLICATE_OF_NEIGHBOUR": [{"neighbour_pu_id": "SIM-00041"}],
    "WORDS_MISMATCH": [
        {"field": f, "figure": 71, "words": 17}
        for f in ("votes_A", "votes_B", "votes_C", "votes_D", "votes_E", "accredited", "rejected")
    ],
    "TYPED_VS_OCR": [
        {"field": "accredited", "typed": 300, "read": 310},
        {"field": "total_cast", "typed": 300, "read": None},
    ],
    "UNIT_CODE_MISMATCH": [
        {"assigned": "SIM-00012", "on_sheet": "SIM-00013", "typed": "SIM-00012"},
        {"assigned": "SIM-00012", "on_sheet": None, "typed": "SIM-00021"},
        {"assigned": "SIM-00012", "on_sheet": "SIM-00013", "typed": "SIM-00021"},
    ],
    "IMAGE_REUSED": [
        {"other_pu_id": "SIM-00500", "distance": 0},
        {"other_pu_id": "SIM-00500", "distance": 4},
    ],
    "PARTY_SUM_UNVERIFIED": [{"votes_sum": 292, "total_valid": 290}],
    "POST_FREEZE_ASSIGNMENT": [{}],
    "CLOSURE_DISPUTED": [{"before_closure": True}, {"before_closure": False}],
    "NOT_CLOSED_BY_OFFICER": [{}],
    "COPY_MISMATCH": [
        {
            "differences": [
                {
                    "field": "votes_A",
                    "values": [{"label": "INEC", "value": 163}, {"label": "Party 1", "value": 63}],
                }
            ]
        },
        {
            "differences": [
                {
                    "field": "accredited",
                    "values": [{"label": "INEC", "value": 300}, {"label": "Party 1", "value": 301}],
                },
                {
                    "field": "votes_E",
                    "values": [
                        {"label": "INEC", "value": 59},
                        {"label": "Observer 1", "value": 95},
                    ],
                },
            ]
        },
    ],
    "IREV_MISMATCH": [{"fields": [{"field": "votes_D", "inec": 30, "irev": 80}]}],
    "SINGLE_SOURCE": [{"role": "INEC"}, {"role": "PARTY"}, {"role": "OBSERVER"}],
}

RENDERED = [(code, details) for code, detail_sets in SAMPLES.items() for details in detail_sets]


def test_every_rule_has_a_template_and_samples() -> None:
    unit_codes = {
        "CLOSURE_DISPUTED",
        "NOT_CLOSED_BY_OFFICER",
        "COPY_MISMATCH",
        "IREV_MISMATCH",
        "SINGLE_SOURCE",
    }
    codes = {r.CODE for r in RULES} | unit_codes
    assert set(TEMPLATES) == codes
    assert set(SAMPLES) == codes


def test_sum_identity_matches_the_contract_example() -> None:
    text = explain(
        "SUM_IDENTITY", {"votes_sum": 696, "rejected": 3, "accredited": 488, "difference": 211}
    )
    assert text.explanation == (
        "Party votes (696) plus rejected votes (3) give 699, but accredited voters are 488. "
        "The difference is 211."
    )
    assert text.benign_causes[:2] == [
        "An arithmetic slip when the form was filled in",
        "A digit misread by OCR",
    ]


def test_sum_identity_digit_swap_hint() -> None:
    swapped = explain(
        "SUM_IDENTITY", {"votes_sum": 300, "rejected": 10, "accredited": 319, "difference": 9}
    )
    assert DIGIT_SWAP_HINT in swapped.benign_causes
    not_swapped = explain(
        "SUM_IDENTITY", {"votes_sum": 696, "rejected": 3, "accredited": 488, "difference": 211}
    )
    assert DIGIT_SWAP_HINT not in not_swapped.benign_causes


@pytest.mark.parametrize(("code", "details"), RENDERED)
def test_explanations_never_use_banned_words(code: str, details: dict[str, Any]) -> None:
    text = explain(code, details)
    for sentence in [text.explanation, *text.benign_causes]:
        words = set(re.findall(r"[a-z]+", sentence.lower()))
        assert not words & set(BANNED), sentence
        assert not re.search(r"\b(OFF|ADM)-", sentence), sentence
        # No party letters: party fields are never named by letter.
        assert not re.search(r"\bvotes_[A-E]\b|\bparty [A-E]\b", sentence, re.IGNORECASE)


@pytest.mark.parametrize(("code", "details"), RENDERED)
def test_explanations_are_short_with_two_to_four_benign_causes(
    code: str, details: dict[str, Any]
) -> None:
    text = explain(code, details)
    assert 2 <= len(text.benign_causes) <= 4
    assert text.explanation.strip()
    assert text.explanation.count(". ") <= 2  # one or two plain sentences
