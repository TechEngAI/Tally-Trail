"""Route access declarations: every /api/v1 route uses exactly one of public() or allow(...).

    @router.get("/health", dependencies=[public()])
    async def health(...): ...

    @router.post("/org/invites")
    async def propose(principal: OrgAdminDep, ...): ...

allow() also enforces the pending-organisation rule, so no route can forget it: an ORG_ADMIN or
OFFICER whose organisation is PENDING gets ORG_PENDING on any method other than GET/HEAD.
The permission-matrix test reads `access_kind` / `access_roles` from these dependencies.
"""

from typing import Annotated, Any, Literal

from fastapi import Depends, Request

from app.api.deps import PrincipalDep
from app.core.errors import AppError, ErrorCode
from app.db.enums import OrgStatus, UserRole
from app.services.auth import Principal

AccessKind = Literal["public", "roles"]

FORBIDDEN_MESSAGE = "Your role does not allow this action."
ORG_PENDING_MESSAGE = "Your organisation has not been approved yet."
READ_METHODS = frozenset({"GET", "HEAD"})
PENDING_BLOCKED_ROLES = frozenset({UserRole.ORG_ADMIN, UserRole.OFFICER})


class PublicAccess:
    """Dependency marking a route as public (no token needed)."""

    access_kind: AccessKind = "public"
    access_roles: frozenset[UserRole] = frozenset()

    async def __call__(self) -> None:
        return None


class RoleAccess:
    """Dependency requiring a valid token whose role is in `access_roles`."""

    access_kind: AccessKind = "roles"

    def __init__(self, roles: frozenset[UserRole]) -> None:
        if not roles:
            raise ValueError("allow() needs at least one role")
        self.access_roles = roles

    async def __call__(self, request: Request, principal: PrincipalDep) -> Principal:
        if principal.role not in self.access_roles:
            raise AppError(ErrorCode.FORBIDDEN, FORBIDDEN_MESSAGE)
        if (
            principal.role in PENDING_BLOCKED_ROLES
            and principal.org_status == OrgStatus.PENDING
            and request.method.upper() not in READ_METHODS
        ):
            raise AppError(ErrorCode.ORG_PENDING, ORG_PENDING_MESSAGE)
        return principal


# FastAPI's Depends() returns an untyped marker object.
def public() -> Any:
    """Mark a route as public: no access token is read or required."""
    return Depends(PublicAccess())


def allow(*roles: UserRole) -> Any:
    """Require a token whose role is one of `roles` (FORBIDDEN otherwise); returns the Principal."""
    return Depends(RoleAccess(frozenset(roles)))


ALL_ROLES = (UserRole.OFFICER, UserRole.ORG_ADMIN, UserRole.PLATFORM_ADMIN)

OfficerDep = Annotated[Principal, allow(UserRole.OFFICER)]
OrgAdminDep = Annotated[Principal, allow(UserRole.ORG_ADMIN)]
PlatformAdminDep = Annotated[Principal, allow(UserRole.PLATFORM_ADMIN)]
AnyUserDep = Annotated[Principal, allow(*ALL_ROLES)]
