"""Every endpoint in docs/api-contract.md §3–§11, with its success status and fixture."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    method: str
    path: str  # relative to /api/v1
    status: int
    fixture: str | None  # file name in fixtures/ without .json; None for 204 responses
    public: bool = False


ROUTES: tuple[Route, ...] = (
    # §3 Health
    Route("GET", "/health", 200, "get_health", public=True),
    # §4 Auth
    Route("POST", "/auth/login", 200, "post_auth_login", public=True),
    Route("POST", "/auth/refresh", 200, "post_auth_refresh", public=True),
    # Public since contract v1.1: the refresh token is the authority.
    Route("POST", "/auth/logout", 204, None, public=True),
    Route("GET", "/me", 200, "get_me"),
    # §5 Organisations
    Route("POST", "/orgs/requests", 201, "post_orgs_requests", public=True),
    Route("GET", "/platform/orgs", 200, "get_platform_orgs"),
    Route("POST", "/platform/orgs/{org_id}/approve", 200, "post_platform_orgs_approve"),
    Route("POST", "/platform/orgs/{org_id}/suspend", 200, "post_platform_orgs_suspend"),
    # §6 Elections
    Route("GET", "/elections/current", 200, "get_elections_current", public=True),
    Route("POST", "/platform/elections", 201, "post_platform_elections"),
    Route("PATCH", "/platform/elections/{election_id}", 200, "patch_platform_elections"),
    # §7 Roster
    Route("POST", "/org/invites", 201, "post_org_invites"),
    Route("GET", "/org/invites", 200, "get_org_invites"),
    Route("POST", "/org/invites/{invite_id}/approve", 200, "post_org_invites_approve"),
    Route("POST", "/org/invites/{invite_id}/revoke", 200, "post_org_invites_revoke"),
    Route("POST", "/invites/accept", 201, "post_invites_accept", public=True),
    Route("GET", "/org/assignments", 200, "get_org_assignments"),
    Route("POST", "/org/assignments/{assignment_id}/revoke", 200, "post_org_assignments_revoke"),
    Route("POST", "/devices", 201, "post_devices"),
    Route("DELETE", "/devices/{device_id}", 204, None),
    # §8 Uploads
    Route("POST", "/uploads", 201, "post_uploads"),
    Route("GET", "/uploads/{upload_id}", 200, "get_upload"),
    # Authorised by the ?token= query parameter, not a Bearer header.
    Route("GET", "/uploads/{upload_id}/image", 200, "get_upload_image", public=True),
    Route("GET", "/org/uploads", 200, "get_org_uploads"),
    # §9 Units, closure and reveal
    Route("GET", "/org/units", 200, "get_org_units"),
    Route("POST", "/units/{pu_id}/close", 200, "post_units_close"),
    Route("POST", "/units/{pu_id}/closure-confirmations", 201, "post_units_closure_confirmations"),
    # §10 Public
    Route("GET", "/public/units", 200, "get_public_units", public=True),
    Route("GET", "/public/units/{pu_id}/report", 200, "get_public_unit_report", public=True),
    Route("GET", "/public/merkle-roots", 200, "get_public_merkle_roots", public=True),
    Route("GET", "/public/server-key", 200, "get_public_server_key", public=True),
    # §11 Evidence exports
    Route("POST", "/org/exports", 202, "post_org_exports"),
    Route("GET", "/org/exports/{export_id}", 200, "get_org_export"),
    # Authorised by the ?token= query parameter, not a Bearer header.
    Route("GET", "/org/exports/{export_id}/download", 200, "get_org_export_download", public=True),
)
