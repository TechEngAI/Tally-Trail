"""`python -m generator`: render sheets and write ground_truth.jsonl.

    python -m generator --units SIM-00001..SIM-00050 \
        --copies INEC,PARTY_A,PARTY_B,OBSERVER,IREV \
        --scenario scenarios/demo.json --seed 42 --out generated/

Each image's randomness comes from its own RNG seeded by (seed, pu_id, copy), so output is
byte-identical for the same seed and inputs regardless of which other units are generated.
"""

import argparse
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from generator.data import Unit, load_results, load_units
from generator.degrade import degrade, to_jpeg
from generator.render import render_sheet
from generator.scenarios import (
    COPIES,
    Scenario,
    Sheet,
    build_sheet,
    load_scenarios,
    resolve_scenario_path,
    source_role,
)

DEFAULT_COPIES = ("INEC", "PARTY_A", "PARTY_B", "OBSERVER", "IREV")
CLEAN_QUALITY = 92
_RANGE = re.compile(r"^SIM-(\d{5})\.\.SIM-(\d{5})$")


@dataclass(frozen=True)
class Options:
    units: str = "SIM-00001..SIM-00050"
    copies: tuple[str, ...] = DEFAULT_COPIES
    scenario: Path | None = None
    seed: int = 42
    out: Path = Path("generated")
    clean: bool = False
    data_dir: Path = Path("data")
    split: bool = False
    test_fraction: float = 0.2
    workers: int = 1


def rng_for(seed: int, *parts: str) -> random.Random:
    digest = hashlib.sha256("|".join((str(seed), *parts)).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def select_units(spec: str, known: list[str]) -> list[str]:
    """`all`, a range SIM-00001..SIM-00050, or a comma-separated list."""
    if spec == "all":
        return sorted(known)
    match = _RANGE.match(spec)
    if match:
        low, high = int(match.group(1)), int(match.group(2))
        return [pu for pu in sorted(known) if low <= int(pu[4:]) <= high]
    chosen = [part.strip() for part in spec.split(",") if part.strip()]
    missing = [pu for pu in chosen if pu not in known]
    if missing:
        raise ValueError(f"unknown units: {', '.join(missing)}")
    return chosen


def _image_bytes(unit: Unit, copy: str, sheet: Sheet, seed: int, clean: bool) -> bytes:
    rng = rng_for(seed, unit.pu_id, copy)
    rendered = render_sheet(unit, copy, sheet.fields, sheet.words, rng)
    if clean:
        return to_jpeg(rendered.image, CLEAN_QUALITY)
    image, quality = degrade(rendered.image, rng)
    return to_jpeg(image, quality)


def _render_job(job: tuple[Unit, str, Sheet, int, bool]) -> bytes:
    return _image_bytes(*job)


def _override_for(scenario: Scenario | None, copy: str) -> dict[str, Any] | None:
    if scenario is None:
        return None
    if copy == "IREV":  # the mock IReV image shows the INEC copy, plus any IREV-specific change
        merged = {**scenario.copies.get("INEC", {}), **scenario.copies.get("IREV", {})}
        return merged or None
    return scenario.copies.get(copy) or None


def generate(options: Options) -> list[dict[str, Any]]:
    """Write images and ground_truth.jsonl; returns the ground-truth lines."""
    units = load_units(options.data_dir)
    results = load_results(options.data_dir)
    scenarios: dict[str, Scenario] = {}
    if options.scenario is not None:
        scenarios = {
            s.pu_id: s for s in load_scenarios(resolve_scenario_path(str(options.scenario)))
        }
    selected = select_units(options.units, list(results))
    for copy in options.copies:
        if copy not in COPIES:
            raise ValueError(f"unknown copy {copy!r}; choose from {', '.join(COPIES)}")

    jobs: list[tuple[Unit, str, Sheet, int, bool]] = []
    lines: list[dict[str, Any]] = []
    for pu_id in selected:
        scenario = scenarios.get(pu_id)
        copies = list(options.copies)
        if scenario is not None:
            copies += [c for c in COPIES if c in scenario.copies and c not in copies]
        split = None
        if options.split:
            draw = rng_for(options.seed, "split", pu_id).random()
            split = "test" if draw < options.test_fraction else "train"
        for copy in copies:
            sheet = build_sheet(results[pu_id], _override_for(scenario, copy))
            image_unit, image_sheet = units[pu_id], sheet
            if sheet.reuse_image_of is not None:  # a byte copy of another unit's same copy
                other = sheet.reuse_image_of
                image_unit, image_sheet = units[other], build_sheet(results[other], None)
            jobs.append((image_unit, copy, image_sheet, options.seed, options.clean))
            line: dict[str, Any] = {
                "image": f"{copy}/{pu_id}.jpg",
                "pu_id": pu_id,
                "copy": copy,
                "source_role": source_role(copy),
                "seed": options.seed,
                "clean": options.clean,
                "fields": image_sheet.fields,
                "words": image_sheet.words,
                "injected": sheet.injected,
                "scenario": scenario.scenario if scenario is not None else None,
                "note": scenario.note if scenario is not None else None,
            }
            if split is not None:
                line["split"] = split
            lines.append(line)

    # CPU-bound rendering; each image has its own seeded RNG, so worker order cannot change bytes.
    if options.workers > 1:
        with ProcessPoolExecutor(max_workers=options.workers) as pool:
            images = list(pool.map(_render_job, jobs, chunksize=4))
    else:
        images = [_render_job(job) for job in jobs]
    for line, data in zip(lines, images, strict=True):
        target = options.out / line["image"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    options.out.mkdir(parents=True, exist_ok=True)
    with (options.out / "ground_truth.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for line in lines:
            handle.write(json.dumps(line, sort_keys=True, ensure_ascii=False) + "\n")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m generator", description=__doc__.split("\n")[0])
    parser.add_argument(
        "--units", default="SIM-00001..SIM-00050", help="all | SIM-00001..SIM-00050 | list"
    )
    parser.add_argument("--copies", default=",".join(DEFAULT_COPIES))
    parser.add_argument("--scenario", type=Path, default=None, help="e.g. scenarios/demo.json")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path("generated"))
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--clean", action="store_true", help="no photo effects (debugging OCR)")
    parser.add_argument("--split", choices=["test"], default=None, help="mark a held-out test set")
    parser.add_argument("--test-fraction", type=float, default=0.2)
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1, help="render processes")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    options = Options(
        units=args.units,
        copies=tuple(c.strip() for c in args.copies.split(",") if c.strip()),
        scenario=args.scenario,
        seed=args.seed,
        out=args.out,
        clean=args.clean,
        data_dir=args.data_dir,
        split=args.split == "test",
        test_fraction=args.test_fraction,
        workers=max(1, args.workers),
    )
    started = time.perf_counter()
    try:
        lines = generate(options)
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    seconds = time.perf_counter() - started
    print(f"Wrote {len(lines)} images and ground_truth.jsonl to {options.out} in {seconds:.1f} s")
    return 0
