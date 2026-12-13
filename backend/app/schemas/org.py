"""Organisation requests and platform decisions (contract §5)."""

from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.db.models import Organization
from app.schemas.user import Org

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=320)]
Password = Annotated[str, StringConstraints(min_length=12, max_length=128)]


class OrgAdminIn(BaseModel):
    display_name: DisplayName
    email: Email
    password: Password


class OrgRequestIn(BaseModel):
    name: Name
    type: Literal["INEC", "PARTY", "OBSERVER"]
    party_label: Literal["A", "B", "C", "D", "E"] | None
    admin: OrgAdminIn


class AdminPseudonym(BaseModel):
    pseudonym: str


class OrgRequestOut(BaseModel):
    org: Org
    admin: AdminPseudonym


class SuspendIn(BaseModel):
    # Reasons are permanent ledger text, max 500 characters (contract §1.9).
    reason: Annotated[str, StringConstraints(max_length=500)]


def org_out(org: Organization) -> Org:
    """Map an organisation row to Org (§2.2)."""
    return Org(
        id=org.id,
        name=org.name,
        type=org.type,
        status=org.status,
        party_label=org.party_label,
        created_at=org.created_at,
        approved_at=org.approved_at,
    )
