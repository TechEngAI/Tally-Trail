"""Unit (contract §2.4), closure and closure confirmations (§9)."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.db.models import PollingUnit
from app.schemas.common import UtcDatetime


class UnitOut(BaseModel):
    pu_id: str
    zone: str
    state: str
    lga: str
    ward: str
    settlement: str
    registered_voters: int
    network_coverage: str


def unit_out(unit: PollingUnit) -> UnitOut:
    """Map a polling unit row to Unit."""
    return UnitOut(
        pu_id=unit.pu_id,
        zone=unit.zone,
        state=unit.state,
        lga=unit.lga,
        ward=unit.ward,
        settlement=unit.settlement,
        registered_voters=unit.registered_voters,
        network_coverage=unit.network_coverage,
    )


class CloseOut(BaseModel):
    """POST /units/{pu_id}/close (contract §9)."""

    pu_id: str
    closed_at: UtcDatetime
    closed_by: str
    revealed_at: UtcDatetime


class ClosureConfirmationIn(BaseModel):
    """POST /units/{pu_id}/closure-confirmations. A DISPUTE needs a note (checked in the service).

    The note is permanent (it goes into the ledger) and must not hold personal details (§1.9).
    """

    model_config = ConfigDict(extra="forbid")

    verdict: Literal["CONFIRM", "DISPUTE"]
    note: Annotated[str, StringConstraints(max_length=500)] | None = None


class ClosureConfirmationOut(BaseModel):
    pu_id: str
    verdict: Literal["CONFIRM", "DISPUTE"]
    created_at: UtcDatetime
