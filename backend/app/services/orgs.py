"""Organisations: join requests, platform approval and suspension, admin bootstrap."""

import asyncio
import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError, ErrorCode
from app.core.ids import new_pseudonym
from app.core.pagination import PageParams, page
from app.core.passwords import hash_secret
from app.core.time import utcnow
from app.db.enums import OrgStatus, OrgType, UserRole
from app.db.models import Organization, User
from app.ledger import EventType
from app.ledger import append as ledger_append
from app.repositories import orgs as orgs_repo
from app.services import rate_limit
from app.services.auth import Principal
from app.services.identity import normalise_email

ORG_REQUEST_WINDOW_SECONDS = 3600
ORG_REQUEST_LIMIT = 10
PSEUDONYM_ATTEMPTS = 5
PLATFORM_ORG_NAME = "TallyTrail Platform"
SUSPEND_REASON_MIN = 10

VALIDATION_MESSAGE = "The request failed validation."
# Case-insensitive unique index on organizations(lower(name)) (schema v1.4).
NAME_INDEX = "organizations_name_lower_unique"
NAME_TAKEN = {"field": "name", "issue": "already taken"}
CONFLICT_MESSAGE = "Some values are already in use."
NOT_FOUND_MESSAGE = "The resource was not found."


@dataclass(frozen=True)
class OrgRequest:
    name: str
    type: Literal["INEC", "PARTY", "OBSERVER"]
    party_label: str | None
    admin_display_name: str
    admin_email: str
    admin_password: str


@dataclass(frozen=True)
class OrgRequestResult:
    org: Organization
    admin_pseudonym: str


def _validation(field: str, issue: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_FAILED, VALIDATION_MESSAGE, details=[{"field": field, "issue": issue}]
    )


async def check_org_request_rate(
    session_factory: async_sessionmaker[AsyncSession], client_ip: str
) -> None:
    """Count this attempt (committed separately) and refuse after 10 per hour per IP."""
    bucket = f"orgreq:ip:{client_ip}"
    async with session_factory() as session, session.begin():
        count = await rate_limit.hit(session, bucket, ORG_REQUEST_WINDOW_SECONDS)
    if count > ORG_REQUEST_LIMIT:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "Too many organisation requests. Try again later.",
            headers={"Retry-After": str(rate_limit.retry_after(ORG_REQUEST_WINDOW_SECONDS))},
        )


def validate_org_request(request: OrgRequest) -> OrgRequest:
    """Cross-field rules and email normalisation (pure). Raises VALIDATION_FAILED."""
    if request.type == OrgType.PARTY and request.party_label is None:
        raise _validation("party_label", "required for PARTY organisations (A–E)")
    if request.type != OrgType.PARTY and request.party_label is not None:
        raise _validation("party_label", "must be null unless type is PARTY")
    email = normalise_email(request.admin_email, field="admin.email")
    return OrgRequest(
        name=request.name,
        type=request.type,
        party_label=request.party_label,
        admin_display_name=request.admin_display_name,
        admin_email=email,
        admin_password=request.admin_password,
    )


async def _unique_pseudonym(session: AsyncSession, prefix: Literal["OFF", "ADM"]) -> str:
    for _ in range(PSEUDONYM_ATTEMPTS):
        candidate = new_pseudonym(prefix)
        if not await orgs_repo.pseudonym_taken(session, candidate):
            return candidate
    raise RuntimeError("could not allocate a unique pseudonym")


async def request_org(session: AsyncSession, raw: OrgRequest) -> OrgRequestResult:
    """Create a PENDING organisation and its first ORG_ADMIN. Raises VALIDATION_FAILED or
    CONFLICT (details name every field already in use)."""
    request = validate_org_request(raw)
    password_hash = await asyncio.to_thread(hash_secret, request.admin_password)
    async with session.begin():
        conflicts = []
        if await orgs_repo.name_taken(session, request.name):
            conflicts.append(NAME_TAKEN)
        if await orgs_repo.email_taken(session, request.admin_email):
            conflicts.append({"field": "admin.email", "issue": "already used"})
        if request.party_label and await orgs_repo.party_label_taken(session, request.party_label):
            conflicts.append({"field": "party_label", "issue": "already used by another party"})
        if conflicts:
            raise AppError(ErrorCode.CONFLICT, CONFLICT_MESSAGE, details=conflicts)

        pseudonym = await _unique_pseudonym(session, "ADM")
        org = Organization(
            name=request.name,
            type=OrgType(request.type),
            status=OrgStatus.PENDING,
            party_label=request.party_label,
        )
        try:
            async with session.begin_nested():
                await orgs_repo.add(session, org)
                admin = User(
                    org_id=org.id,
                    role=UserRole.ORG_ADMIN,
                    email=request.admin_email,
                    display_name=request.admin_display_name,
                    pseudonym=pseudonym,
                    password_hash=password_hash,
                )
                await orgs_repo.add(session, admin)
        except IntegrityError as exc:  # a concurrent request took the name, email or label
            details = [NAME_TAKEN] if NAME_INDEX in str(exc.orig) else None
            raise AppError(ErrorCode.CONFLICT, CONFLICT_MESSAGE, details=details) from exc
        await ledger_append(
            session,
            EventType.ORG_REQUESTED,
            pseudonym,
            {
                "org_id": str(org.id),
                "name": org.name,
                "type": org.type.value,
                "party_label": org.party_label,
                "admin": pseudonym,
            },
        )
    return OrgRequestResult(org=org, admin_pseudonym=pseudonym)


async def list_orgs(
    session: AsyncSession, status: OrgStatus | None, params: PageParams
) -> tuple[list[Organization], str | None]:
    """Non-platform organisations, oldest first, one page."""
    async with session.begin():
        rows = await orgs_repo.list_orgs(session, status, params.cursor, params.limit)
    return page(rows, params.limit, key=lambda org: (org.created_at, org.id))


async def _locked_org(session: AsyncSession, org_id: uuid.UUID) -> Organization:
    org = await orgs_repo.get_for_update(session, org_id)
    if org is None or org.type == OrgType.PLATFORM:
        raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
    return org


async def approve_org(
    session: AsyncSession, principal: Principal, org_id: uuid.UUID
) -> Organization:
    """Approve a PENDING organisation. Raises NOT_FOUND or CONFLICT (not PENDING)."""
    async with session.begin():
        org = await _locked_org(session, org_id)
        if org.status != OrgStatus.PENDING:
            raise AppError(ErrorCode.CONFLICT, "Only a pending organisation can be approved.")
        org.status = OrgStatus.APPROVED
        org.approved_by = principal.user_id
        org.approved_at = utcnow()
        await session.flush()
        await ledger_append(
            session, EventType.ORG_APPROVED, principal.pseudonym, {"org_id": str(org.id)}
        )
    return org


def validate_suspend_reason(reason: str) -> str:
    """At least 10 non-space characters. Raises VALIDATION_FAILED."""
    if len("".join(reason.split())) < SUSPEND_REASON_MIN:
        raise _validation("reason", "must contain at least 10 non-space characters")
    return reason.strip()


async def suspend_org(
    session: AsyncSession, principal: Principal, org_id: uuid.UUID, reason: str
) -> Organization:
    """Suspend a PENDING or APPROVED organisation and revoke its users' refresh tokens.

    Raises VALIDATION_FAILED, NOT_FOUND or CONFLICT (already suspended).
    """
    reason = validate_suspend_reason(reason)
    async with session.begin():
        org = await _locked_org(session, org_id)
        if org.status == OrgStatus.SUSPENDED:
            raise AppError(ErrorCode.CONFLICT, "The organisation is already suspended.")
        now = utcnow()
        org.status = OrgStatus.SUSPENDED
        await session.flush()
        await orgs_repo.revoke_org_refresh_tokens(session, org.id, now)
        await ledger_append(
            session,
            EventType.ORG_SUSPENDED,
            principal.pseudonym,
            {"org_id": str(org.id), "reason": reason},
        )
    return org


async def create_platform_admin(
    session: AsyncSession, email: str, display_name: str, password: str
) -> str:
    """Operator bootstrap: ensure the PLATFORM org exists, then add a PLATFORM_ADMIN.

    Returns the pseudonym. Raises VALIDATION_FAILED or CONFLICT (email exists). No ledger
    entry (operator command, CLAUDE.md §8).
    """
    email = normalise_email(email)
    display_name = display_name.strip()
    if not 2 <= len(display_name) <= 120:
        raise _validation("display_name", "must be 2–120 characters")
    if not 12 <= len(password) <= 128:
        raise _validation("password", "must be 12–128 characters")
    password_hash = await asyncio.to_thread(hash_secret, password)
    async with session.begin():
        if await orgs_repo.email_taken(session, email):
            raise AppError(
                ErrorCode.CONFLICT,
                CONFLICT_MESSAGE,
                details=[{"field": "email", "issue": "already used"}],
            )
        org = await orgs_repo.get_platform_org(session)
        if org is None:
            org = Organization(
                name=PLATFORM_ORG_NAME,
                type=OrgType.PLATFORM,
                status=OrgStatus.APPROVED,
                approved_at=utcnow(),
            )
            await orgs_repo.add(session, org)
        pseudonym = await _unique_pseudonym(session, "ADM")
        await orgs_repo.add(
            session,
            User(
                org_id=org.id,
                role=UserRole.PLATFORM_ADMIN,
                email=email,
                display_name=display_name,
                pseudonym=pseudonym,
                password_hash=password_hash,
            ),
        )
    return pseudonym
