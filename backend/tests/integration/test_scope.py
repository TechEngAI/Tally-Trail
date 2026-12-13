"""Scope helpers: unit assignments and org-owned lookups (BE-05)."""

import uuid

import pytest
from sqlalchemy import update

from app.core.errors import AppError
from app.db.enums import OrgType, UserRole
from app.db.models import Assignment, Election, Organization, User
from app.db.session import get_sessionmaker
from app.services.auth import Principal
from app.services.scope import get_owned_or_404, require_assignment
from tests.factories import make_assignment, make_election, make_org, make_user


def principal_of(user: User, org: Organization) -> Principal:
    return Principal(user.id, org.id, org.type, org.status, user.role, user.pseudonym)


@pytest.fixture
async def org() -> Organization:
    return await make_org(OrgType.PARTY, party_label="C")


@pytest.fixture
async def officer(org: Organization) -> User:
    return await make_user(org, UserRole.OFFICER)


async def test_require_assignment_returns_active_assignment(
    org: Organization, officer: User
) -> None:
    election = await make_election()
    assignment = await make_assignment(officer, "SIM-00012", election)
    async with get_sessionmaker()() as session:
        found = await require_assignment(
            session, principal_of(officer, org), "SIM-00012", election.id
        )
    assert found.id == assignment.id


async def test_require_assignment_returns_not_assigned_for_other_unit(
    org: Organization, officer: User
) -> None:
    election = await make_election()
    await make_assignment(officer, "SIM-00012", election)
    async with get_sessionmaker()() as session:
        with pytest.raises(AppError) as excinfo:
            await require_assignment(session, principal_of(officer, org), "SIM-00013", election.id)
    assert excinfo.value.code == "NOT_ASSIGNED"
    assert excinfo.value.status == 403


async def test_require_assignment_returns_not_assigned_for_revoked_assignment(
    org: Organization, officer: User
) -> None:
    election = await make_election()
    assignment = await make_assignment(officer, "SIM-00012", election)
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Assignment)
            .where(Assignment.id == assignment.id)
            .values(revoked_at=assignment.assigned_at)
        )
    async with get_sessionmaker()() as session:
        with pytest.raises(AppError) as excinfo:
            await require_assignment(session, principal_of(officer, org), "SIM-00012", election.id)
    assert excinfo.value.code == "NOT_ASSIGNED"


async def test_require_assignment_returns_not_assigned_for_colleagues_unit(
    org: Organization, officer: User
) -> None:
    colleague = await make_user(org, UserRole.OFFICER)
    election = await make_election()
    await make_assignment(colleague, "SIM-00012", election)
    async with get_sessionmaker()() as session:
        with pytest.raises(AppError) as excinfo:
            await require_assignment(session, principal_of(officer, org), "SIM-00012", election.id)
    assert excinfo.value.code == "NOT_ASSIGNED"


async def test_get_owned_or_404_hides_other_org_rows(org: Organization, officer: User) -> None:
    election = await make_election()
    mine = await make_assignment(officer, "SIM-00012", election)
    other_org = await make_org(OrgType.OBSERVER)
    other_officer = await make_user(other_org, UserRole.OFFICER)
    theirs = await make_assignment(other_officer, "SIM-00012", election)

    async with get_sessionmaker()() as session:
        found = await get_owned_or_404(session, Assignment, mine.id, org.id)
        assert found.id == mine.id
        for row_id, org_id in ((theirs.id, org.id), (mine.id, other_org.id)):
            with pytest.raises(AppError) as excinfo:
                await get_owned_or_404(session, Assignment, row_id, org_id)
            assert excinfo.value.code == "NOT_FOUND"
            assert excinfo.value.status == 404


async def test_get_owned_or_404_rejects_tables_without_org_id() -> None:
    async with get_sessionmaker()() as session:
        with pytest.raises(TypeError):
            await get_owned_or_404(session, Election, uuid.uuid4(), uuid.uuid4())
