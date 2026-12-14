"""Generator: determinism, banner, ground truth, no EXIF, scenarios."""

import io
import json
import random
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from generator.cli import Options, generate
from generator.data import NUMERIC_FIELDS, load_results, load_units
from generator.render import BANNER, render_sheet
from generator.scenarios import (
    SPECIAL_KEYS,
    apply_value,
    build_sheet,
    load_scenarios,
    resolve_scenario_path,
)

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "data"
DEMO = resolve_scenario_path("scenarios/demo.json")
SEVEN = {
    "consistent", "inec_differs", "collusion_observer_differs", "image_reused",
    "post_freeze_officer", "never_closed", "tamper_test",
}  # fmt: skip


@pytest.fixture(scope="module")
def first_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, list[dict[str, Any]]]:
    out = tmp_path_factory.mktemp("run1")
    lines = generate(
        Options(
            units="SIM-00001..SIM-00010", scenario=DEMO, seed=42, out=out, data_dir=DATA, workers=4
        )
    )
    return out, lines


def _files(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_same_seed_gives_byte_identical_output(
    first_run: tuple[Path, list[dict[str, Any]]], tmp_path: Path
) -> None:
    out, _ = first_run
    generate(  # different worker count: order of rendering must not matter
        Options(
            units="SIM-00001..SIM-00010",
            scenario=DEMO,
            seed=42,
            out=tmp_path,
            data_dir=DATA,
            workers=2,
        )
    )
    first, second = _files(out), _files(tmp_path)
    assert set(first) == set(second)
    assert "ground_truth.jsonl" in first
    for name in first:
        assert first[name] == second[name], name


def test_other_seed_changes_images(
    first_run: tuple[Path, list[dict[str, Any]]], tmp_path: Path
) -> None:
    out, _ = first_run
    generate(Options(units="SIM-00001", copies=("INEC",), seed=43, out=tmp_path, data_dir=DATA))
    assert (tmp_path / "INEC" / "SIM-00001.jpg").read_bytes() != (
        out / "INEC" / "SIM-00001.jpg"
    ).read_bytes()


def test_banner_on_every_rendered_sheet() -> None:
    units, results = load_units(DATA), load_results(DATA)
    for pu_id in ("SIM-00001", "SIM-00002", "SIM-00003"):
        sheet = build_sheet(results[pu_id], None)
        rendered = render_sheet(units[pu_id], "INEC", sheet.fields, sheet.words, random.Random(1))
        image = rendered.image.convert("L")
        top, bottom = rendered.banners
        assert top.bottom < 150, "banner at the top"
        assert bottom.top > image.height - 150, "banner at the bottom"
        for box in (top, bottom):
            crop = image.crop((box.left + 6, box.top + 6, box.right - 6, box.bottom - 6))
            dark = sum(crop.histogram()[:100])
            assert dark > 2000, "banner text is drawn"
            assert box.right - box.left > 900, "banner spans the sheet"
    assert "SIMULATED RESULT SHEET" in BANNER and "NOT AN INEC DOCUMENT" in BANNER


def test_banner_survives_photo_effects(first_run: tuple[Path, list[dict[str, Any]]]) -> None:
    out, lines = first_run
    for line in lines[:8]:
        image = Image.open(out / line["image"]).convert("L")
        for band in (
            image.crop((0, 0, image.width, 260)),
            image.crop((0, image.height - 260, image.width, image.height)),
        ):
            dark = sum(band.histogram()[:90])
            assert dark > 2000, line["image"]


def test_ground_truth_equals_csv_row_plus_overrides(
    first_run: tuple[Path, list[dict[str, Any]]],
) -> None:
    _, lines = first_run
    results = load_results(DATA)
    assert len(lines) >= 50
    for line in lines:
        injected = line["injected"] or {}
        source = injected.get("reuse_image_of", line["pu_id"])
        expected = dict(results[source])
        if "reuse_image_of" not in injected:
            for key, value in injected.items():
                if key not in SPECIAL_KEYS:
                    expected[key] = apply_value(int(expected[key]), value)
        assert line["fields"] == expected, line["image"]


def test_images_have_no_exif(first_run: tuple[Path, list[dict[str, Any]]]) -> None:
    out, lines = first_run
    for line in lines:
        data = (out / line["image"]).read_bytes()
        image = Image.open(io.BytesIO(data))
        assert len(image.getexif()) == 0, line["image"]
        assert "exif" not in image.info
        assert b"Exif\x00\x00" not in data[:4096]


def test_ground_truth_jsonl_matches_return_value(
    first_run: tuple[Path, list[dict[str, Any]]],
) -> None:
    out, lines = first_run
    written = [
        json.loads(row)
        for row in (out / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert written == lines
    first = written[0]
    assert set(first) == {
        "image", "pu_id", "copy", "source_role", "seed", "clean", "fields", "words", "injected",
        "scenario", "note",
    }  # fmt: skip


def test_demo_covers_the_seven_scenarios() -> None:
    assert {s.scenario for s in load_scenarios(DEMO)} == SEVEN


def test_each_scenarios_copies_differ_exactly_as_declared() -> None:
    results = load_results(DATA)
    for scenario in load_scenarios(DEMO):
        base = results[scenario.pu_id]
        for copy, override in scenario.copies.items():
            sheet = build_sheet(base, override)
            if "reuse_image_of" in override:
                assert sheet.reuse_image_of == override["reuse_image_of"] != scenario.pu_id
                continue
            changed = {f for f in NUMERIC_FIELDS if sheet.fields[f] != base[f]}
            declared = {k for k in override if k not in SPECIAL_KEYS}
            assert changed == declared, (scenario.scenario, copy)
        if scenario.scenario in {
            "post_freeze_officer",
            "never_closed",
            "tamper_test",
            "consistent",
        }:
            assert all(not o for o in scenario.copies.values()), scenario.scenario
    by_name = {s.scenario: s for s in load_scenarios(DEMO)}
    collusion = by_name["collusion_observer_differs"].copies
    assert collusion["INEC"] == collusion["PARTY_B"] and collusion["OBSERVER"] == {}
    differs = by_name["inec_differs"].copies
    assert differs["INEC"] and all(not v for k, v in differs.items() if k != "INEC")


def test_reused_image_is_byte_identical(
    first_run: tuple[Path, list[dict[str, Any]]], tmp_path: Path
) -> None:
    out, _ = first_run
    generate(Options(units="SIM-00007", copies=("PARTY_B",), seed=42, out=tmp_path, data_dir=DATA))
    assert (out / "PARTY_B" / "SIM-00006.jpg").read_bytes() == (
        tmp_path / "PARTY_B" / "SIM-00007.jpg"
    ).read_bytes()


def test_words_mismatch_and_overrides() -> None:
    base = load_results(DATA)["SIM-00001"]
    sheet = build_sheet(base, {"words_mismatch": "votes_C"})
    assert sheet.fields == dict(base)
    assert sheet.words["votes_C"] != sheet.words["votes_B"]
    assert apply_value(63, "+100") == 163
    assert apply_value(63, "-3") == 60
    assert apply_value(63, 5) == 5
    assert apply_value(163, "swap_digits") == 136
    with pytest.raises(ValueError):
        apply_value(7, "swap_digits")
    with pytest.raises(ValueError):
        build_sheet(base, {"not_a_field": 1})


def test_split_is_fixed_by_seed(tmp_path: Path) -> None:
    options = Options(
        units="SIM-00001..SIM-00020",
        copies=("INEC",),
        seed=42,
        data_dir=DATA,
        split=True,
        out=tmp_path / "a",
    )
    first = {line["pu_id"]: line["split"] for line in generate(options)}
    again = {
        line["pu_id"]: line["split"]
        for line in generate(Options(**{**options.__dict__, "out": tmp_path / "b"}))
    }
    assert first == again
    assert set(first.values()) == {"train", "test"}
