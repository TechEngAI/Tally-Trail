"""Unit (contract §2.4)."""

from pydantic import BaseModel

from app.db.models import PollingUnit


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
