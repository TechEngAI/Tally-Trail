from decimal import Decimal

import pytest

from app.services.polling_units import RowError, UnitRow, parse_row, parse_units

GOOD = {
    "pu_id": "SIM-00001",
    "zone": "North Central",
    "state": "Benue",
    "lga": "Benue LGA-1",
    "ward": "Benue L1-W1",
    "settlement": "urban",
    "registered_voters": "1279",
    "accessible_venue": "False",
    "has_grid_power": "True",
    "network_coverage": "none",
    "distance_to_lga_hq_km": "22.2",
}


def test_good_row_parses_and_ignores_extra_columns() -> None:
    row = parse_row(GOOD, 2)
    assert isinstance(row, UnitRow)
    assert row.registered_voters == 1279
    assert row.distance_to_lga_hq_km == Decimal("22.2")


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("pu_id", "SIM-1", "pu_id"),
        ("pu_id", "", "pu_id is empty"),
        ("settlement", "suburban", "settlement"),
        ("network_coverage", "5G", "network_coverage"),
        ("registered_voters", "-1", "negative"),
        ("registered_voters", "many", "not a number"),
        ("distance_to_lga_hq_km", "far", "distance"),
    ],
)
def test_bad_values_are_reported(field: str, value: str, reason: str) -> None:
    error = parse_row({**GOOD, field: value}, 7)
    assert isinstance(error, RowError)
    assert error.line == 7
    assert reason in error.reason


def test_empty_distance_is_null() -> None:
    row = parse_row({**GOOD, "distance_to_lga_hq_km": ""}, 2)
    assert isinstance(row, UnitRow)
    assert row.distance_to_lga_hq_km is None


def test_duplicate_pu_id_is_an_error() -> None:
    units, errors = parse_units(GOOD.keys(), [GOOD, GOOD])
    assert len(units) == 1
    assert errors == [RowError(3, "duplicate pu_id SIM-00001 (line 2)")]


def test_missing_column_is_an_error() -> None:
    header = [k for k in GOOD if k != "zone"]
    units, errors = parse_units(header, [])
    assert units == []
    assert "zone" in errors[0].reason
