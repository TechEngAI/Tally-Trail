"""Election (contract §2.3) and the platform create/update bodies (§6)."""

import uuid
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.schemas.common import UtcDatetime
from app.services.election_phase import ElectionPhase

ElectionName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)
]
RevealHours = Annotated[int, Field(ge=1, le=168)]


class ElectionOut(BaseModel):
    id: uuid.UUID
    name: str
    polls_open_at: UtcDatetime
    polls_close_at: UtcDatetime
    roster_freeze_at: UtcDatetime
    auto_reveal_after_hours: int
    phase: ElectionPhase


class ElectionCreateIn(BaseModel):
    name: ElectionName
    polls_open_at: AwareDatetime
    polls_close_at: AwareDatetime
    roster_freeze_at: AwareDatetime | None = None
    auto_reveal_after_hours: RevealHours = 24


class ElectionPatchIn(BaseModel):
    """Any subset of the create fields. Omitted = unchanged; roster_freeze_at: null = reset."""

    name: ElectionName | None = None
    polls_open_at: AwareDatetime | None = None
    polls_close_at: AwareDatetime | None = None
    roster_freeze_at: AwareDatetime | None = None
    auto_reveal_after_hours: RevealHours | None = None
