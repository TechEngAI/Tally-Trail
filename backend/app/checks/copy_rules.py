"""Per-copy checks (BE-13): exact rules over one extracted upload. Pure: values in, findings out.

Each rule is a `Rule` with `CODE`, `VERSION` and `SEVERITY`, called with a `CopyContext`. A rule
that needs a value whose `final` is None does not fire: it never guesses. Rules return findings,
never verdicts; the explainer (app.checks.explain) turns each one into plain words.

Symmetry (the job, not the rule, writes the flags):
- DUPLICATE_OF_NEIGHBOUR: the later unit carries the flag. Checking unit N compares it with the
  previous unit (flag N) and with the next unit (flag N+1's matching copy).
- IMAGE_REUSED: both uploads carry the flag.
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from app.db.enums import FlagSeverity

RULE_VERSION = "1.0.0"
PHASH_MAX_DISTANCE = 6

VOTE_FIELDS: tuple[str, ...] = ("votes_A", "votes_B", "votes_C", "votes_D", "votes_E")
# Fields the uploader types (pu_code is checked by UNIT_CODE_MISMATCH, not TYPED_VS_OCR).
TYPED_TOTALS: tuple[str, ...] = ("accredited", "total_valid", "rejected", "total_cast")
# Order in which fields are examined (first finding wins: one flag per upload and code).
FIELD_ORDER: tuple[str, ...] = (
    "pu_code",
    "registered",
    "accredited",
    *VOTE_FIELDS,
    "rejected",
    "total_valid",
    "total_cast",
)

# Flag details are JSON: scalars, or lists and objects of them (unit flags list differences).
Detail = int | str | None | list["Detail"] | dict[str, "Detail"]
Details = dict[str, Detail]
Votes = tuple[int, int, int, int, int]


@dataclass(frozen=True)
class FieldView:
    """One reconciled field (upload_fields row). pu_code values are the unit number."""

    read1: int | None = None
    read2: int | None = None
    words: int | None = None
    typed: int | None = None
    final: int | None = None
    confidence: str = "LOW"
    verified: bool = False


@dataclass(frozen=True)
class NeighbourCopy:
    """A verified copy from the same org for a neighbouring unit in the same ward."""

    upload_id: uuid.UUID
    pu_id: str
    votes: Votes


@dataclass(frozen=True)
class OtherImage:
    """Another upload in the election, for a different unit."""

    upload_id: uuid.UUID
    pu_id: str
    image_sha256: str
    image_phash: str


@dataclass(frozen=True)
class CopyContext:
    upload_id: uuid.UUID
    pu_id: str
    ward: str
    registered_on_file: int
    fields: Mapping[str, FieldView]
    is_post_freeze: bool = False
    image_sha256: str = ""
    image_phash: str = ""
    # Verified copies (same org) of the previous / next unit in the ward.
    previous_copies: tuple[NeighbourCopy, ...] = ()
    next_copies: tuple[NeighbourCopy, ...] = ()
    other_images: tuple[OtherImage, ...] = ()

    def field(self, name: str) -> FieldView:
        return self.fields.get(name, FieldView())

    def final(self, name: str) -> int | None:
        return self.field(name).final


@dataclass(frozen=True)
class Finding:
    """A rule result. `upload_id`/`pu_id` name the upload that carries the flag."""

    check_code: str
    rule_version: str
    severity: FlagSeverity
    upload_id: uuid.UUID
    pu_id: str
    details: Details = field(default_factory=dict)


RuleFn = Callable[["Rule", CopyContext], list[Finding]]


@dataclass(frozen=True)
class Rule:
    CODE: str
    SEVERITY: FlagSeverity
    check: RuleFn
    VERSION: str = RULE_VERSION

    def __call__(self, ctx: CopyContext) -> list[Finding]:
        return self.check(self, ctx)

    def here(self, ctx: CopyContext, details: Details) -> Finding:
        """A finding carried by the upload being checked."""
        return Finding(self.CODE, self.VERSION, self.SEVERITY, ctx.upload_id, ctx.pu_id, details)

    def on(self, upload_id: uuid.UUID, pu_id: str, details: Details) -> Finding:
        """A finding carried by another upload (symmetry rules)."""
        return Finding(self.CODE, self.VERSION, self.SEVERITY, upload_id, pu_id, details)


def rule(code: str, severity: FlagSeverity) -> Callable[[RuleFn], Rule]:
    def wrap(fn: RuleFn) -> Rule:
        return Rule(code, severity, fn)

    return wrap


# --- helpers -------------------------------------------------------------------------------------


def pu_code_text(number: int | None) -> str | None:
    """12 -> "SIM-00012" (pu_code is stored as its number, rendered as the code)."""
    return None if number is None else f"SIM-{number:05d}"


def pu_number(pu_id: str) -> int:
    return int(pu_id.removeprefix("SIM-"))


def final_votes(ctx: CopyContext) -> Votes | None:
    """The five verified party votes, or None if any is unverified."""
    values = [ctx.final(name) for name in VOTE_FIELDS]
    if any(v is None for v in values):
        return None
    a, b, c, d, e = (v for v in values if v is not None)
    return (a, b, c, d, e)


def agreed(view: FieldView) -> int | None:
    """The OCR candidate: both reads present and equal, else None."""
    if view.read1 is not None and view.read1 == view.read2:
        return view.read1
    return None


def phash_distance(a: str, b: str) -> int | None:
    """Hamming distance between two 64-bit hex perceptual hashes; None if either is malformed."""
    try:
        return (int(a, 16) ^ int(b, 16)).bit_count()
    except ValueError:
        return None


def image_distance(ctx: CopyContext, other: OtherImage) -> int | None:
    """0 for identical bytes; else the pHash distance if within the threshold; else None."""
    if ctx.image_sha256 and ctx.image_sha256 == other.image_sha256:
        return 0
    if not ctx.image_phash or not other.image_phash:
        return None
    distance = phash_distance(ctx.image_phash, other.image_phash)
    return distance if distance is not None and distance <= PHASH_MAX_DISTANCE else None


# --- rules ---------------------------------------------------------------------------------------


@rule("OVERVOTE", FlagSeverity.HIGH)
def overvote(self: Rule, ctx: CopyContext) -> list[Finding]:
    accredited = ctx.final("accredited")
    if accredited is None or accredited <= ctx.registered_on_file:
        return []
    return [self.here(ctx, {"accredited": accredited, "registered": ctx.registered_on_file})]


@rule("SUM_IDENTITY", FlagSeverity.HIGH)
def sum_identity(self: Rule, ctx: CopyContext) -> list[Finding]:
    votes = final_votes(ctx)
    rejected, accredited = ctx.final("rejected"), ctx.final("accredited")
    if votes is None or rejected is None or accredited is None:
        return []
    votes_sum = sum(votes)
    if votes_sum + rejected == accredited:
        return []
    details: Details = {
        "votes_sum": votes_sum,
        "rejected": rejected,
        "accredited": accredited,
        "difference": abs(votes_sum + rejected - accredited),
    }
    return [self.here(ctx, details)]


@rule("ROUND_NUMBERS", FlagSeverity.MEDIUM)
def round_numbers(self: Rule, ctx: CopyContext) -> list[Finding]:
    votes = final_votes(ctx)
    if votes is None or len(set(votes)) != 1:
        return []
    value = votes[0]
    if value <= 0 or value % 10 != 0:
        return []
    return [self.here(ctx, {"value": value})]


@rule("DUPLICATE_OF_NEIGHBOUR", FlagSeverity.MEDIUM)
def duplicate_of_neighbour(self: Rule, ctx: CopyContext) -> list[Finding]:
    votes = final_votes(ctx)
    if votes is None:
        return []
    findings: list[Finding] = []
    previous = sorted(
        (c for c in ctx.previous_copies if c.votes == votes), key=lambda c: str(c.upload_id)
    )
    if previous:
        findings.append(self.here(ctx, {"neighbour_pu_id": previous[0].pu_id}))
    # The later unit carries the flag, whichever copy was checked first.
    for copy in ctx.next_copies:
        if copy.votes == votes:
            findings.append(self.on(copy.upload_id, copy.pu_id, {"neighbour_pu_id": ctx.pu_id}))
    return findings


@rule("WORDS_MISMATCH", FlagSeverity.MEDIUM)
def words_mismatch(self: Rule, ctx: CopyContext) -> list[Finding]:
    for name in FIELD_ORDER:
        if name == "pu_code":
            continue  # the unit code is never written in words
        view = ctx.field(name)
        figure = agreed(view)
        if figure is not None and view.words is not None and view.words != figure:
            return [self.here(ctx, {"field": name, "figure": figure, "words": view.words})]
    return []


@rule("TYPED_VS_OCR", FlagSeverity.MEDIUM)
def typed_vs_ocr(self: Rule, ctx: CopyContext) -> list[Finding]:
    for name in TYPED_TOTALS:
        view = ctx.field(name)
        if view.typed is None or view.read1 is None or view.read2 is None:
            continue
        if view.read1 != view.typed and view.read2 != view.typed:
            details: Details = {"field": name, "typed": view.typed, "read": agreed(view)}
            return [self.here(ctx, details)]
    return []


@rule("UNIT_CODE_MISMATCH", FlagSeverity.HIGH)
def unit_code_mismatch(self: Rule, ctx: CopyContext) -> list[Finding]:
    assigned = pu_number(ctx.pu_id)
    view = ctx.field("pu_code")
    on_sheet = agreed(view)
    sheet_differs = on_sheet is not None and on_sheet != assigned
    typed_differs = view.typed is not None and view.typed != assigned
    if not (sheet_differs or typed_differs):
        return []
    details: Details = {
        "assigned": ctx.pu_id,
        "on_sheet": pu_code_text(on_sheet),
        "typed": pu_code_text(view.typed),
    }
    return [self.here(ctx, details)]


@rule("IMAGE_REUSED", FlagSeverity.HIGH)
def image_reused(self: Rule, ctx: CopyContext) -> list[Finding]:
    matches: list[tuple[int, OtherImage]] = []
    for other in ctx.other_images:
        if other.pu_id == ctx.pu_id or other.upload_id == ctx.upload_id:
            continue  # a resubmission for the same unit is not reuse
        distance = image_distance(ctx, other)
        if distance is not None:
            matches.append((distance, other))
    if not matches:
        return []
    matches.sort(key=lambda m: (m[0], m[1].pu_id, str(m[1].upload_id)))
    best_distance, best = matches[0]
    findings = [self.here(ctx, {"other_pu_id": best.pu_id, "distance": best_distance})]
    for distance, other in matches:  # both uploads carry the flag
        findings.append(
            self.on(other.upload_id, other.pu_id, {"other_pu_id": ctx.pu_id, "distance": distance})
        )
    return findings


@rule("PARTY_SUM_UNVERIFIED", FlagSeverity.LOW)
def party_sum_unverified(self: Rule, ctx: CopyContext) -> list[Finding]:
    candidates = [agreed(ctx.field(name)) for name in VOTE_FIELDS]
    total_valid = ctx.field("total_valid").typed
    if total_valid is None or any(c is None for c in candidates):
        return []
    votes_sum = sum(c for c in candidates if c is not None)
    if votes_sum == total_valid:
        return []
    return [self.here(ctx, {"votes_sum": votes_sum, "total_valid": total_valid})]


@rule("POST_FREEZE_ASSIGNMENT", FlagSeverity.INFO)
def post_freeze_assignment(self: Rule, ctx: CopyContext) -> list[Finding]:
    return [self.here(ctx, {})] if ctx.is_post_freeze else []


RULES: tuple[Rule, ...] = (
    overvote,
    sum_identity,
    round_numbers,
    duplicate_of_neighbour,
    words_mismatch,
    typed_vs_ocr,
    unit_code_mismatch,
    image_reused,
    party_sum_unverified,
    post_freeze_assignment,
)


def run_rules(ctx: CopyContext, rules: tuple[Rule, ...] = RULES) -> list[Finding]:
    """Every finding of every rule, in rule order, at most one per (upload, code)."""
    seen: set[tuple[uuid.UUID, str]] = set()
    findings: list[Finding] = []
    for check in rules:
        for finding in check(ctx):
            key = (finding.upload_id, finding.check_code)
            if key not in seen:
                seen.add(key)
                findings.append(finding)
    return findings
