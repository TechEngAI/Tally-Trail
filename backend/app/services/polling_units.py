"""Load polling units from the starter CSV (validation is pure; loading is one transaction)."""

import csv
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import polling_units as units_repo

PU_ID_PATTERN = re.compile(r"^SIM-[0-9]{5}$")
SETTLEMENTS = frozenset({"urban", "rural"})
NETWORKS = frozenset({"none", "2G", "3G", "4G"})
REQUIRED_COLUMNS = (
    "pu_id",
    "zone",
    "state",
    "lga",
    "ward",
    "settlement",
    "registered_voters",
    "network_coverage",
    "distance_to_lga_hq_km",
)


@dataclass(frozen=True)
class UnitRow:
    pu_id: str
    zone: str
    state: str
    lga: str
    ward: str
    settlement: str
    registered_voters: int
    network_coverage: str
    distance_to_lga_hq_km: Decimal | None


@dataclass(frozen=True)
class RowError:
    line: int  # line number in the file (the header is line 1)
    reason: str


@dataclass(frozen=True)
class LoadResult:
    total: int
    new: int
    updated: int


class InvalidUnitsFile(Exception):
    """The CSV has invalid rows; nothing was loaded."""

    def __init__(self, errors: list[RowError]) -> None:
        super().__init__(f"{len(errors)} invalid row(s)")
        self.errors = errors


def parse_row(raw: Mapping[str, str | None], line: int) -> UnitRow | RowError:
    """Validate one CSV row. Returns the parsed row or the first problem found."""

    def value(name: str) -> str:
        return (raw.get(name) or "").strip()

    for name in ("pu_id", "zone", "state", "lga", "ward", "settlement", "network_coverage"):
        if not value(name):
            return RowError(line, f"{name} is empty")
    pu_id = value("pu_id")
    if not PU_ID_PATTERN.match(pu_id):
        return RowError(line, f"pu_id {pu_id!r} does not match SIM-#####")
    if value("settlement") not in SETTLEMENTS:
        return RowError(line, f"settlement {value('settlement')!r} is not urban or rural")
    if value("network_coverage") not in NETWORKS:
        return RowError(line, f"network_coverage {value('network_coverage')!r} is not valid")
    try:
        voters = int(value("registered_voters"))
    except ValueError:
        return RowError(line, f"registered_voters {value('registered_voters')!r} is not a number")
    if voters < 0:
        return RowError(line, "registered_voters is negative")
    distance: Decimal | None = None
    if value("distance_to_lga_hq_km"):
        try:
            distance = Decimal(value("distance_to_lga_hq_km")).quantize(Decimal("0.1"))
        except InvalidOperation:
            return RowError(line, "distance_to_lga_hq_km is not a number")
        if abs(distance) >= Decimal("100000"):
            return RowError(line, "distance_to_lga_hq_km is out of range")
    return UnitRow(
        pu_id=pu_id,
        zone=value("zone"),
        state=value("state"),
        lga=value("lga"),
        ward=value("ward"),
        settlement=value("settlement"),
        registered_voters=voters,
        network_coverage=value("network_coverage"),
        distance_to_lga_hq_km=distance,
    )


def parse_units(
    header: Iterable[str], rows: Iterable[Mapping[str, str | None]]
) -> tuple[list[UnitRow], list[RowError]]:
    """Validate every row. Extra columns (accessible_venue, has_grid_power) are ignored."""
    missing = [c for c in REQUIRED_COLUMNS if c not in set(header)]
    if missing:
        return [], [RowError(1, f"missing column(s): {', '.join(missing)}")]
    units: list[UnitRow] = []
    errors: list[RowError] = []
    seen: dict[str, int] = {}
    for line, raw in enumerate(rows, start=2):
        parsed = parse_row(raw, line)
        if isinstance(parsed, RowError):
            errors.append(parsed)
            continue
        if parsed.pu_id in seen:
            errors.append(
                RowError(line, f"duplicate pu_id {parsed.pu_id} (line {seen[parsed.pu_id]})")
            )
            continue
        seen[parsed.pu_id] = line
        units.append(parsed)
    return units, errors


def read_units_file(path: Path) -> list[UnitRow]:
    """Read and validate the CSV. Raises InvalidUnitsFile listing every bad row."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        units, errors = parse_units(reader.fieldnames or [], reader)
    if errors:
        raise InvalidUnitsFile(errors)
    return units


async def load_units(session: AsyncSession, units: list[UnitRow]) -> LoadResult:
    """Upsert units in one transaction; unchanged rows are left alone. Raises on DB errors."""
    async with session.begin():
        new, updated = await units_repo.upsert_units(session, units)
    return LoadResult(total=len(units), new=new, updated=updated)
