"""Contract §13 (endpoint and role matrix), transcribed. Checked by test_permission_matrix.

Combined rows are expanded to one entry per real endpoint path from the contract. Rows marked
"own", "own org", "assigned", "INEC, assigned" or "PARTY/OBSERVER, assigned" list the role only;
the finer rule is enforced in services.

Signed-link routes (contract v1.2 §13) are PUBLIC: no access token, the ?token= link is the
authority, checked by the route itself.
"""

from typing import Final, Literal

from app.db.enums import UserRole

Public = Literal["PUBLIC"]
PUBLIC: Final[Public] = "PUBLIC"
Access = Public | frozenset[UserRole]

OFFICER = frozenset({UserRole.OFFICER})
ORG_ADMIN = frozenset({UserRole.ORG_ADMIN})
PLATFORM_ADMIN = frozenset({UserRole.PLATFORM_ADMIN})
OFFICER_OR_ORG_ADMIN = frozenset({UserRole.OFFICER, UserRole.ORG_ADMIN})
ANY_USER = frozenset({UserRole.OFFICER, UserRole.ORG_ADMIN, UserRole.PLATFORM_ADMIN})

P = "/api/v1"

PERMISSIONS: Final[dict[tuple[str, str], Access]] = {
    # GET /health
    ("GET", f"{P}/health"): PUBLIC,
    # POST /auth/login, /auth/refresh, /auth/logout
    ("POST", f"{P}/auth/login"): PUBLIC,
    ("POST", f"{P}/auth/refresh"): PUBLIC,
    ("POST", f"{P}/auth/logout"): PUBLIC,
    # GET /me
    ("GET", f"{P}/me"): ANY_USER,
    # POST /orgs/requests
    ("POST", f"{P}/orgs/requests"): PUBLIC,
    # GET /platform/orgs, POST approve/suspend
    ("GET", f"{P}/platform/orgs"): PLATFORM_ADMIN,
    ("POST", f"{P}/platform/orgs/{{org_id}}/approve"): PLATFORM_ADMIN,
    ("POST", f"{P}/platform/orgs/{{org_id}}/suspend"): PLATFORM_ADMIN,
    # GET /elections/current
    ("GET", f"{P}/elections/current"): PUBLIC,
    # POST/PATCH /platform/elections
    ("POST", f"{P}/platform/elections"): PLATFORM_ADMIN,
    ("PATCH", f"{P}/platform/elections/{{election_id}}"): PLATFORM_ADMIN,
    # /org/invites (all)
    ("POST", f"{P}/org/invites"): ORG_ADMIN,
    ("GET", f"{P}/org/invites"): ORG_ADMIN,
    ("POST", f"{P}/org/invites/{{invite_id}}/approve"): ORG_ADMIN,
    ("POST", f"{P}/org/invites/{{invite_id}}/revoke"): ORG_ADMIN,
    # GET /platform/invites, POST /platform/invites/{id}/approve (contract v1.6)
    ("GET", f"{P}/platform/invites"): PLATFORM_ADMIN,
    ("POST", f"{P}/platform/invites/{{invite_id}}/approve"): PLATFORM_ADMIN,
    # POST /invites/accept
    ("POST", f"{P}/invites/accept"): PUBLIC,
    # /org/assignments (all)
    ("GET", f"{P}/org/assignments"): ORG_ADMIN,
    ("POST", f"{P}/org/assignments/{{assignment_id}}/revoke"): ORG_ADMIN,
    # POST /devices
    ("POST", f"{P}/devices"): OFFICER,
    # DELETE /devices/{id}: own (OFFICER), own org (ORG_ADMIN)
    ("DELETE", f"{P}/devices/{{device_id}}"): OFFICER_OR_ORG_ADMIN,
    # POST /uploads: OFFICER (assigned)
    ("POST", f"{P}/uploads"): OFFICER,
    # GET /uploads/{id}: own (OFFICER), own org (ORG_ADMIN)
    ("GET", f"{P}/uploads/{{upload_id}}"): OFFICER_OR_ORG_ADMIN,
    # GET /uploads/{id}/image?token=…: signed link
    ("GET", f"{P}/uploads/{{upload_id}}/image"): PUBLIC,
    # GET /org/uploads, /org/units, /org/exports
    ("GET", f"{P}/org/uploads"): ORG_ADMIN,
    ("GET", f"{P}/org/units"): ORG_ADMIN,
    ("POST", f"{P}/org/exports"): ORG_ADMIN,
    ("GET", f"{P}/org/exports/{{export_id}}"): ORG_ADMIN,
    # GET /org/exports/{id}/download?token=…: signed link
    ("GET", f"{P}/org/exports/{{export_id}}/download"): PUBLIC,
    # POST /units/{pu_id}/close: OFFICER (INEC, assigned)
    ("POST", f"{P}/units/{{pu_id}}/close"): OFFICER,
    # POST /units/{pu_id}/closure-confirmations: OFFICER (PARTY/OBSERVER, assigned)
    ("POST", f"{P}/units/{{pu_id}}/closure-confirmations"): OFFICER,
    # /public/*
    ("GET", f"{P}/public/units"): PUBLIC,
    ("GET", f"{P}/public/units/{{pu_id}}/report"): PUBLIC,
    ("GET", f"{P}/public/merkle-roots"): PUBLIC,
    ("GET", f"{P}/public/server-key"): PUBLIC,
}
