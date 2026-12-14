"""Read the starter CSVs (never anomaly_labels_HELD_OUT.csv)."""

import csv
from dataclasses import dataclass
from pathlib import Path

FIELDS = (
    "pu_code", "registered", "accredited", "votes_A", "votes_B", "votes_C", "votes_D", "votes_E",
    "rejected", "total_valid", "total_cast",
)  # fmt: skip
NUMERIC_FIELDS = FIELDS[1:]


@dataclass(frozen=True)
class Unit:
    pu_id: str
    state: str
    lga: str
    ward: str


def load_units(data_dir: Path) -> dict[str, Unit]:
    with (data_dir / "polling_units_synthetic.csv").open(newline="", encoding="utf-8") as handle:
        return {
            row["pu_id"]: Unit(row["pu_id"], row["state"], row["lga"], row["ward"])
            for row in csv.DictReader(handle)
        }


def load_results(data_dir: Path) -> dict[str, dict[str, int | str]]:
    """Base sheet fields per unit: the CSV row, with total_valid = votes A–E and
    total_cast = total_valid + rejected."""
    results: dict[str, dict[str, int | str]] = {}
    with (data_dir / "results_synthetic.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            votes = {f"votes_{p}": int(row[f"votes_{p}"]) for p in "ABCDE"}
            rejected = int(row["rejected_votes"])
            total_valid = sum(votes.values())
            results[row["pu_id"]] = {
                "pu_code": row["pu_id"],
                "registered": int(row["registered_voters"]),
                "accredited": int(row["accredited_voters"]),
                **votes,
                "rejected": rejected,
                "total_valid": total_valid,
                "total_cast": total_valid + rejected,
            }
    return results
