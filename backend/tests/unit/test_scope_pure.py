import uuid

import pytest

from app.core.errors import AppError
from app.db.enums import OrgStatus, OrgType, SourceRole, UserRole
from app.services.auth import Principal
from app.services.scope import require_source, source_role


def principal(org_type: OrgType) -> Principal:
    role = UserRole.PLATFORM_ADMIN if org_type == OrgType.PLATFORM else UserRole.OFFICER
    return Principal(uuid.uuid4(), uuid.uuid4(), org_type, OrgStatus.APPROVED, role, "OFF-3a9c1f")


@pytest.mark.parametrize(
    ("org_type", "expected"),
    [
        (OrgType.INEC, SourceRole.INEC),
        (OrgType.PARTY, SourceRole.PARTY),
        (OrgType.OBSERVER, SourceRole.OBSERVER),
    ],
)
def test_source_role_mapping(org_type: OrgType, expected: SourceRole) -> None:
    assert source_role(principal(org_type)) == expected


def test_source_role_mapping_forbidden_for_platform() -> None:
    with pytest.raises(AppError) as excinfo:
        source_role(principal(OrgType.PLATFORM))
    assert excinfo.value.code == "FORBIDDEN"
    assert excinfo.value.status == 403


def test_require_source_allows_and_refuses() -> None:
    assert require_source(principal(OrgType.INEC), {SourceRole.INEC}) == SourceRole.INEC
    for org_type in (OrgType.PARTY, OrgType.OBSERVER):
        with pytest.raises(AppError) as excinfo:
            require_source(principal(org_type), {SourceRole.INEC})
        assert excinfo.value.code == "FORBIDDEN"
    allowed = {SourceRole.PARTY, SourceRole.OBSERVER}
    assert require_source(principal(OrgType.OBSERVER), allowed) == SourceRole.OBSERVER
