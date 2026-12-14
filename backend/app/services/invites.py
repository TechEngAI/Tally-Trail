"""Invites: propose, approve (two-person rule), revoke, accept, roster freeze, lazy expiry.

Expiry is lazy (contract v1.2 §7): a PROPOSED or APPROVED invite past `expires_at` is reported as
EXPIRED on every read, and persisted as EXPIRED when approve, revoke or accept touches it (no
ledger entry, CLAUDE.md §8). Those operations then fail as usual; the EXPIRED write is committed
first so it sticks.

The one-time code is returned only by approve, never stored in plain text, never logged.
"""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import invite_codes
from app.core.errors import AppError, ErrorCode
from app.core.pagination import PageParams, page
from app.core.passwords import hash_secret
from app.core.time import utcnow
from app.db.enums import InviteStatus, OrgStatus, UserRole
from app.db.models import Assignment, Invite, Organization, User
from app.ledger import EventType
from app.ledger import append as ledger_append
from app.repositories import invites as invites_repo
from app.services import elections as elections_service
from app.services import rate_limit
from app.services.auth import AuthResult, Principal, issue_tokens
from app.services.identity import normalise_email, normalise_phone
from app.services.pseudonyms import unique_pseudonym
from app.services.secrets_policy import validate_password, validate_pin

INVITE_TTL = timedelta(hours=48)
REASON_MIN = 10
ACCEPT_WINDOW_SECONDS = 3600
ACCEPT_LIMIT = 10
CODE_ATTEMPTS = 5
OPEN = (InviteStatus.PROPOSED, InviteStatus.APPROVED)

VALIDATION_MESSAGE = "The request failed validation."
NOT_FOUND_MESSAGE = "The resource was not found."
CODE_INVALID_MESSAGE = "The invite code is not valid."
ROSTER_FROZEN_MESSAGE = (
    "The roster is frozen; a reason of at least 10 non-space characters is required."
)


@dataclass(frozen=True)
class ProposeInput:
    role: Literal["OFFICER", "ORG_ADMIN"]
    election_id: uuid.UUID | None
    invitee_name: str
    invitee_email: str | None
    invitee_phone: str | None
    pu_id: str | None
    reason: str | None


@dataclass(frozen=True)
class InviteView:
    """An invite as the contract shows it: effective status and pseudonyms, never user ids."""

    invite: Invite
    status: InviteStatus
    proposed_by: str | None
    approved_by: str | None
    accepted_by: str | None


def _validation(field: str, issue: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_FAILED, VALIDATION_MESSAGE, details=[{"field": field, "issue": issue}]
    )


def effective_status(invite: Invite, now: datetime) -> InviteStatus:
    """PROPOSED/APPROVED past expires_at -> EXPIRED; otherwise the stored status."""
    if invite.status in OPEN and invite.expires_at <= now:
        return InviteStatus.EXPIRED
    return invite.status


def has_freeze_reason(reason: str | None) -> bool:
    """At least 10 non-space characters."""
    return reason is not None and len("".join(reason.split())) >= REASON_MIN


def _expire_if_due(invite: Invite, now: datetime) -> bool:
    """Persist lazy expiry on a locked row; True if the invite was just marked EXPIRED."""
    if invite.status in OPEN and invite.expires_at <= now:
        invite.status = InviteStatus.EXPIRED
        return True
    return False


async def _views(session: AsyncSession, invites: list[Invite], now: datetime) -> list[InviteView]:
    ids = {
        user_id
        for invite in invites
        for user_id in (invite.proposed_by, invite.approved_by, invite.accepted_user)
        if user_id is not None
    }
    names = await invites_repo.pseudonyms(session, ids)

    def name(user_id: uuid.UUID | None) -> str | None:
        return names.get(user_id) if user_id is not None else None

    return [
        InviteView(
            invite=invite,
            status=effective_status(invite, now),
            proposed_by=name(invite.proposed_by),
            approved_by=name(invite.approved_by),
            accepted_by=name(invite.accepted_user),
        )
        for invite in invites
    ]


async def _view(session: AsyncSession, invite: Invite, now: datetime) -> InviteView:
    return (await _views(session, [invite], now))[0]


def _normalise_contacts(data: ProposeInput) -> tuple[str | None, str | None]:
    email = normalise_email(data.invitee_email, "invitee_email") if data.invitee_email else None
    phone = normalise_phone(data.invitee_phone, "invitee_phone") if data.invitee_phone else None
    if email is None and phone is None:
        raise _validation("invitee_email", "invitee_email or invitee_phone is required")
    return email, phone


# ---- propose -----------------------------------------------------------------------------


async def propose(session: AsyncSession, principal: Principal, data: ProposeInput) -> InviteView:
    """Propose an uploader (OFFICER) or a second admin (ORG_ADMIN).

    Raises VALIDATION_FAILED, NOT_FOUND (not the current election), ALREADY_ASSIGNED, CONFLICT
    (open invite for the unit, or email/phone already used) or ROSTER_FROZEN.
    """
    email, phone = _normalise_contacts(data)
    if data.role == "OFFICER":
        if data.election_id is None:
            raise _validation("election_id", "required for OFFICER invites")
        if data.pu_id is None:
            raise _validation("pu_id", "required for OFFICER invites")
    else:
        if data.election_id is not None:
            raise _validation("election_id", "must be null for ORG_ADMIN invites")
        if data.pu_id is not None:
            raise _validation("pu_id", "must be null for ORG_ADMIN invites")

    now = utcnow()
    async with session.begin():
        is_post_freeze = False
        if data.role == "OFFICER":
            assert data.election_id is not None and data.pu_id is not None  # noqa: S101 (checked)
            election = await elections_service.get_current(session)
            if election is None or election.id != data.election_id:
                raise AppError(ErrorCode.NOT_FOUND, "The election was not found.")
            if not await invites_repo.unit_exists(session, data.pu_id):
                raise _validation("pu_id", "unknown polling unit")
            await invites_repo.lock_unit_proposals(
                session, org_id=principal.org_id, pu_id=data.pu_id
            )
            if await invites_repo.active_assignment_exists(
                session, org_id=principal.org_id, election_id=election.id, pu_id=data.pu_id
            ):
                raise AppError(
                    ErrorCode.ALREADY_ASSIGNED,
                    "Your organisation already has an active uploader for this unit.",
                )
            if await invites_repo.open_invite_exists(
                session, org_id=principal.org_id, election_id=election.id, pu_id=data.pu_id, now=now
            ):
                raise AppError(ErrorCode.CONFLICT, "An open invite already exists for this unit.")
            is_post_freeze = now >= election.roster_freeze_at

        conflicts = []
        if email and await invites_repo.user_email_taken(session, email):
            conflicts.append({"field": "invitee_email", "issue": "already used by a user"})
        if phone and await invites_repo.user_phone_taken(session, phone):
            conflicts.append({"field": "invitee_phone", "issue": "already used by a user"})
        if conflicts:
            raise AppError(ErrorCode.CONFLICT, "Some values are already in use.", details=conflicts)

        if is_post_freeze and not has_freeze_reason(data.reason):
            raise AppError(ErrorCode.ROSTER_FROZEN, ROSTER_FROZEN_MESSAGE)

        invite = Invite(
            election_id=data.election_id,
            org_id=principal.org_id,
            role=UserRole(data.role),
            invitee_name=data.invitee_name,
            invitee_email=email,
            invitee_phone=phone,
            pu_id=data.pu_id,
            status=InviteStatus.PROPOSED,
            proposed_by=principal.user_id,
            is_post_freeze=is_post_freeze,
            reason=data.reason.strip() if data.reason else None,
            expires_at=now + INVITE_TTL,
        )
        await invites_repo.add(session, invite)
        await ledger_append(
            session,
            EventType.INVITE_PROPOSED,
            principal.pseudonym,
            {
                "invite_id": str(invite.id),
                "org_id": str(invite.org_id),
                "role": data.role,
                "pu_id": invite.pu_id,
                "election_id": str(invite.election_id) if invite.election_id else None,
                "is_post_freeze": is_post_freeze,
            },
        )
        return await _view(session, invite, now)


# ---- list ----------------------------------------------------------------------------------


async def list_invites(
    session: AsyncSession,
    principal: Principal,
    status: InviteStatus | None,
    pu_id: str | None,
    params: PageParams,
) -> tuple[list[InviteView], str | None]:
    """The caller's org invites, newest first; `status` filters on the effective status."""
    now = utcnow()
    async with session.begin():
        rows = await invites_repo.list_for_org(
            session,
            org_id=principal.org_id,
            status=status,
            pu_id=pu_id,
            now=now,
            cursor=params.cursor,
            limit=params.limit,
        )
        items, next_cursor = page(rows, params.limit, key=lambda i: (i.created_at, i.id))
        return await _views(session, items, now), next_cursor


# ---- approve -------------------------------------------------------------------------------


async def _new_code(session: AsyncSession) -> tuple[str, str]:
    for _ in range(CODE_ATTEMPTS):
        code = invite_codes.generate()
        digest = invite_codes.code_hash(code)
        if not await invites_repo.code_hash_taken(session, digest):
            return code, digest
    raise RuntimeError("could not allocate a unique invite code")


async def approve(
    session: AsyncSession, principal: Principal, invite_id: uuid.UUID
) -> tuple[InviteView, str]:
    """Approve another admin's proposal; returns the invite and the one-time code (only here).

    Raises NOT_FOUND, INVITE_NOT_APPROVABLE, SAME_APPROVER or ROSTER_FROZEN.
    """
    now = utcnow()
    expired = False
    async with session.begin():
        invite = await invites_repo.get_for_update(
            session, org_id=principal.org_id, invite_id=invite_id
        )
        if invite is None:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        if _expire_if_due(invite, now):
            expired = True
        else:
            if invite.status != InviteStatus.PROPOSED:
                raise AppError(
                    ErrorCode.INVITE_NOT_APPROVABLE, "Only a proposed invite can be approved."
                )
            if invite.proposed_by == principal.user_id:
                raise AppError(
                    ErrorCode.SAME_APPROVER, "The admin who proposed an invite cannot approve it."
                )
            if invite.role == UserRole.OFFICER and invite.election_id is not None:
                election = await invites_repo.get_election(session, invite.election_id)
                if election is not None and now >= election.roster_freeze_at:
                    if not has_freeze_reason(invite.reason):
                        raise AppError(ErrorCode.ROSTER_FROZEN, ROSTER_FROZEN_MESSAGE)
                    invite.is_post_freeze = True
            view, code = await _record_approval(session, principal, invite, now, {})
    if expired:
        raise AppError(ErrorCode.INVITE_NOT_APPROVABLE, "The invite has expired.")
    return view, code


async def _record_approval(
    session: AsyncSession,
    principal: Principal,
    invite: Invite,
    now: datetime,
    extra_payload: dict[str, object],
) -> tuple[InviteView, str]:
    """Shared approval step on a locked, approvable invite: code, status, ledger, view."""
    code, digest = await _new_code(session)
    invite.code_hash = digest
    invite.status = InviteStatus.APPROVED
    invite.approved_by = principal.user_id
    invite.approved_at = now
    await session.flush()
    await ledger_append(
        session,
        EventType.INVITE_APPROVED,
        principal.pseudonym,
        {"invite_id": str(invite.id), "is_post_freeze": invite.is_post_freeze, **extra_payload},
    )
    return await _view(session, invite, now), code


# ---- platform bootstrap: a second admin while the org has only one (contract v1.6 §7) -------

PLATFORM_FORBIDDEN_MESSAGE = (
    "A platform admin approves only an admin invite of an organisation with one admin."
)


async def platform_approve(
    session: AsyncSession, principal: Principal, invite_id: uuid.UUID
) -> tuple[InviteView, str]:
    """PLATFORM_ADMIN approves an org's second-admin invite; returns the invite and the code.

    Raises NOT_FOUND, FORBIDDEN (officer invite, or the org has two or more active admins) or
    INVITE_NOT_APPROVABLE (not PROPOSED, or expired).
    """
    now = utcnow()
    expired = False
    async with session.begin():
        invite = await invites_repo.get_any_for_update(session, invite_id)
        if invite is None:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        if invite.role != UserRole.ORG_ADMIN:
            raise AppError(ErrorCode.FORBIDDEN, PLATFORM_FORBIDDEN_MESSAGE)
        if _expire_if_due(invite, now):
            expired = True
        else:
            if invite.status != InviteStatus.PROPOSED:
                raise AppError(
                    ErrorCode.INVITE_NOT_APPROVABLE, "Only a proposed invite can be approved."
                )
            # Count under a lock on the org row, so concurrent platform approvals serialise.
            await invites_repo.lock_org(session, invite.org_id)
            if await invites_repo.count_active_admins(session, invite.org_id) != 1:
                raise AppError(ErrorCode.FORBIDDEN, PLATFORM_FORBIDDEN_MESSAGE)
            if invite.proposed_by == principal.user_id:  # never true: platform admins don't propose
                raise AppError(
                    ErrorCode.SAME_APPROVER, "The admin who proposed an invite cannot approve it."
                )
            view, code = await _record_approval(
                session, principal, invite, now, {"via": "platform"}
            )
    if expired:
        raise AppError(ErrorCode.INVITE_NOT_APPROVABLE, "The invite has expired.")
    return view, code


async def list_platform_admin_invites(
    session: AsyncSession, status: InviteStatus, params: PageParams
) -> tuple[list[InviteView], str | None]:
    """Admin invites awaiting platform approval: orgs with exactly one active admin."""
    now = utcnow()
    async with session.begin():
        rows = await invites_repo.list_platform_admin_invites(
            session, status=status, now=now, cursor=params.cursor, limit=params.limit
        )
        items, next_cursor = page(rows, params.limit, key=lambda i: (i.created_at, i.id))
        return await _views(session, items, now), next_cursor


# ---- revoke --------------------------------------------------------------------------------


async def revoke(
    session: AsyncSession, principal: Principal, invite_id: uuid.UUID, reason: str | None
) -> InviteView:
    """Revoke a PROPOSED or APPROVED invite. Raises NOT_FOUND or CONFLICT."""
    now = utcnow()
    expired = False
    async with session.begin():
        invite = await invites_repo.get_for_update(
            session, org_id=principal.org_id, invite_id=invite_id
        )
        if invite is None:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        if _expire_if_due(invite, now):
            expired = True
        else:
            if invite.status not in OPEN:
                raise AppError(
                    ErrorCode.CONFLICT, "Only a proposed or approved invite can be revoked."
                )
            invite.status = InviteStatus.REVOKED
            await session.flush()
            await ledger_append(
                session,
                EventType.INVITE_REVOKED,
                principal.pseudonym,
                {"invite_id": str(invite.id), "reason": reason},
            )
            view = await _view(session, invite, now)
    if expired:
        raise AppError(ErrorCode.CONFLICT, "The invite has expired.")
    return view


# ---- accept --------------------------------------------------------------------------------


async def check_accept_rate(
    session_factory: async_sessionmaker[AsyncSession], client_ip: str
) -> None:
    """Count this attempt (committed separately) and refuse after 10 per hour per IP."""
    async with session_factory() as session, session.begin():
        count = await rate_limit.hit(session, f"accept:ip:{client_ip}", ACCEPT_WINDOW_SECONDS)
    if count > ACCEPT_LIMIT:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "Too many attempts. Try again later.",
            headers={"Retry-After": str(rate_limit.retry_after(ACCEPT_WINDOW_SECONDS))},
        )


async def accept(session: AsyncSession, code: str, secret: str) -> AuthResult:
    """Accept an approved invite: create the user (and assignment for OFFICER) and log them in.

    Raises INVITE_CODE_INVALID, VALIDATION_FAILED, ACCOUNT_DISABLED, CONFLICT or ALREADY_ASSIGNED.
    """
    if invite_codes.normalise(code) is None:
        raise AppError(ErrorCode.INVITE_CODE_INVALID, CODE_INVALID_MESSAGE)
    digest = invite_codes.code_hash(code)
    now = utcnow()
    expired = False
    async with session.begin():
        invite = await invites_repo.get_by_code_hash_for_update(session, digest)
        if invite is None:
            raise AppError(ErrorCode.INVITE_CODE_INVALID, CODE_INVALID_MESSAGE)
        if _expire_if_due(invite, now):
            expired = True
        else:
            if invite.status != InviteStatus.APPROVED:
                raise AppError(ErrorCode.INVITE_CODE_INVALID, CODE_INVALID_MESSAGE)
            result = await _create_invitee(session, invite, secret, now)
    if expired:
        raise AppError(ErrorCode.INVITE_CODE_INVALID, CODE_INVALID_MESSAGE)
    return result


async def _create_invitee(
    session: AsyncSession, invite: Invite, secret: str, now: datetime
) -> AuthResult:
    is_officer = invite.role == UserRole.OFFICER
    if is_officer:
        validate_pin(secret)
    else:
        validate_password(secret)

    org = await session.get(Organization, invite.org_id)
    if org is None or org.status != OrgStatus.APPROVED:
        raise AppError(ErrorCode.ACCOUNT_DISABLED, "This organisation is not active.")

    conflicts = []
    if invite.invitee_email and await invites_repo.user_email_taken(session, invite.invitee_email):
        conflicts.append({"field": "invitee_email", "issue": "already used by a user"})
    if invite.invitee_phone and await invites_repo.user_phone_taken(session, invite.invitee_phone):
        conflicts.append({"field": "invitee_phone", "issue": "already used by a user"})
    if conflicts:
        raise AppError(ErrorCode.CONFLICT, "Some values are already in use.", details=conflicts)

    password_hash = await asyncio.to_thread(hash_secret, secret)
    pseudonym = await unique_pseudonym(session, "OFF" if is_officer else "ADM")
    user = User(
        org_id=invite.org_id,
        role=invite.role,
        email=invite.invitee_email,
        phone=invite.invitee_phone,
        display_name=invite.invitee_name,
        pseudonym=pseudonym,
        password_hash=password_hash,
    )
    await invites_repo.add(session, user)

    assignment: Assignment | None = None
    if is_officer:
        assert invite.election_id is not None and invite.pu_id is not None  # noqa: S101 (DB check)
        assignment = Assignment(
            election_id=invite.election_id,
            org_id=invite.org_id,
            user_id=user.id,
            pu_id=invite.pu_id,
            invite_id=invite.id,
            is_post_freeze=invite.is_post_freeze,
        )
        try:
            async with session.begin_nested():
                await invites_repo.add(session, assignment)
        except IntegrityError as exc:  # assignments_one_active: the unit is taken
            raise AppError(
                ErrorCode.ALREADY_ASSIGNED,
                "Your organisation already has an active uploader for this unit.",
            ) from exc

    invite.status = InviteStatus.ACCEPTED
    invite.accepted_user = user.id
    invite.accepted_at = now
    await session.flush()

    await ledger_append(
        session, EventType.INVITE_ACCEPTED, pseudonym, {"invite_id": str(invite.id)}
    )
    if assignment is not None:
        await ledger_append(
            session,
            EventType.ASSIGNMENT_CREATED,
            pseudonym,
            {
                "assignment_id": str(assignment.id),
                "org_id": str(assignment.org_id),
                "election_id": str(assignment.election_id),
                "pu_id": assignment.pu_id,
                "is_post_freeze": assignment.is_post_freeze,
            },
        )
    return await issue_tokens(session, user, org, now)
