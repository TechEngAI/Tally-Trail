import uuid
from datetime import UTC, datetime

import pytest

from app.core.encoding import b64url_encode
from app.core.errors import AppError
from app.core.pagination import Cursor, decode_cursor, encode_cursor, page

T0 = datetime(2026, 12, 13, 9, 15, 2, 123456, tzinfo=UTC)


def test_cursor_round_trip() -> None:
    row_id = uuid.uuid4()
    cursor = encode_cursor(T0, row_id)
    assert "=" not in cursor
    assert decode_cursor(cursor) == Cursor(T0, row_id)


@pytest.mark.parametrize(
    "bad",
    [
        "not-a-cursor",
        b64url_encode(b"[]"),
        b64url_encode(b'{"t":"2026-12-13T09:15:02.123456Z"}'),
        b64url_encode(b'{"t":"yesterday","i":"x"}'),
        b64url_encode(b'{"t":"2026-12-13T09:15:02.123456Z","i":"not-a-uuid"}'),
        b64url_encode(b"\xff\xfe"),
    ],
)
def test_invalid_cursor_is_validation_failed(bad: str) -> None:
    with pytest.raises(AppError) as excinfo:
        decode_cursor(bad)
    assert excinfo.value.code == "VALIDATION_FAILED"
    assert excinfo.value.details == [{"field": "cursor", "issue": "invalid cursor"}]


def test_page_trims_extra_row_and_points_after_last_item() -> None:
    rows = [(T0, uuid.uuid4()) for _ in range(3)]
    items, next_cursor = page(rows, 2, key=lambda r: r)
    assert items == rows[:2]
    assert next_cursor is not None
    assert decode_cursor(next_cursor) == Cursor(*rows[1])


def test_last_page_has_null_cursor() -> None:
    rows = [(T0, uuid.uuid4()) for _ in range(2)]
    assert page(rows, 2, key=lambda r: r) == (rows, None)
    assert page([], 2, key=lambda r: r) == ([], None)
