"""python -m app.cli load-units, run as a real subprocess against the test database."""

import csv
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.db import get_engine
from tests.integration.conftest import BACKEND_DIR, UNITS_CSV

# The CLI runs in a subprocess and commits for real.
pytestmark = pytest.mark.committing


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (fixed interpreter and arguments)
        [sys.executable, "-m", "app.cli", *args],
        cwd=BACKEND_DIR,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


async def unit_count() -> int:
    async with get_engine().connect() as conn:
        return int((await conn.execute(text("SELECT count(*) FROM polling_units"))).scalar_one())


def write_csv(path: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def read_csv() -> tuple[list[dict[str, str]], list[str]]:
    with UNITS_CSV.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader), list(reader.fieldnames or [])


async def test_load_units_loads_900_and_rerun_changes_nothing() -> None:
    # Start from an empty table (every referencing table was truncated by clean_tables).
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM polling_units"))

    first = run_cli("load-units", str(UNITS_CSV))
    assert first.returncode == 0, first.stderr
    assert first.stdout.strip() == "Loaded 900 polling units (900 new, 0 updated)"
    assert await unit_count() == 900

    second = run_cli("load-units", str(UNITS_CSV))
    assert second.returncode == 0, second.stderr
    assert second.stdout.strip() == "Loaded 900 polling units (0 new, 0 updated)"
    assert await unit_count() == 900


async def test_changed_row_is_updated(tmp_path: Path) -> None:
    rows, fields = read_csv()
    rows[0] = {**rows[0], "registered_voters": str(int(rows[0]["registered_voters"]) + 1)}
    changed = tmp_path / "changed.csv"
    write_csv(changed, rows, fields)
    try:
        result = run_cli("load-units", str(changed))
        assert result.stdout.strip() == "Loaded 900 polling units (0 new, 1 updated)"
    finally:
        restore = run_cli("load-units", str(UNITS_CSV))
        assert "(0 new, 1 updated)" in restore.stdout


async def test_csv_with_one_bad_row_loads_nothing_and_names_the_row(tmp_path: Path) -> None:
    rows, fields = read_csv()
    rows = rows[:5] + [{**rows[0], "pu_id": "SIM-99999"}] + rows[5:]
    rows[1] = {**rows[1], "settlement": "suburban"}
    bad = tmp_path / "bad.csv"
    write_csv(bad, rows, fields)

    async with get_engine().connect() as conn:
        before = await conn.execute(text("SELECT count(*) FROM polling_units"))
        count_before = before.scalar_one()

    result = run_cli("load-units", str(bad))
    assert result.returncode == 1
    assert "line 3" in result.stderr
    assert "settlement" in result.stderr
    assert result.stdout == ""
    assert await unit_count() == count_before
    async with get_engine().connect() as conn:
        new_unit = await conn.execute(
            text("SELECT count(*) FROM polling_units WHERE pu_id = 'SIM-99999'")
        )
        assert new_unit.scalar_one() == 0
