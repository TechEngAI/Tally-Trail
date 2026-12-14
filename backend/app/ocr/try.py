"""Manual check: read sheet images with the configured OCR slot and print results and timings.

    python -m app.ocr.try <image> [<image> ...] [--slot 1|2] [--truth generated/ground_truth.jsonl]

Uses the real settings (API keys, models, cache). Makes real API calls unless the cache already
holds the read. For a person to run; never run in tests. With --truth, each figure is compared
with the generator's ground truth, and per-image and overall accuracy is printed.
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from app.core.config import get_settings
from app.ocr.client import OcrConfigError, client_for_slot
from app.ocr.schema import FIGURE_FIELDS

_CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


def _load_truth(path: Path) -> dict[str, dict[str, object]]:
    """Ground-truth fields keyed by resolved image path."""
    truth: dict[str, dict[str, object]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            truth[str((path.parent / record["image"]).resolve())] = record["fields"]
    return truth


async def _run(images: list[Path], slot: int, truth_path: Path | None) -> int:
    settings = get_settings()
    try:
        client = client_for_slot(settings, 1 if slot == 1 else 2)
    except OcrConfigError as exc:
        print(f"OCR slot {slot} is not configured: {exc}", file=sys.stderr)
        return 2
    truth = _load_truth(truth_path) if truth_path else {}
    print(
        f"slot {slot}: provider={client.provider} model={client.model} "
        f"prompt={client.prompt_version} cache={settings.ocr_cache}"
    )
    correct = compared = 0
    total_seconds = 0.0
    for image_path in images:
        content_type = _CONTENT_TYPES.get(image_path.suffix.lower())
        if content_type is None:
            print(f"{image_path}: skipped (not .jpg/.jpeg/.png)")
            continue
        started = time.perf_counter()
        read = await client.read(image_path.read_bytes(), content_type)
        seconds = time.perf_counter() - started
        total_seconds += seconds
        print(f"\n{image_path}  ({seconds:.2f} s)")
        if read.result is None:
            print(f"  error: {read.error}")
        else:
            print(json.dumps(read.result.model_dump(), indent=2))
        expected = truth.get(str(image_path.resolve()))
        if expected is not None:
            figures = read.result.figures.model_dump() if read.result else {}
            fields = ["pu_code", *FIGURE_FIELDS]
            got = {**figures, "pu_code": read.result.pu_code if read.result else None}
            right = [name for name in fields if got.get(name) == expected.get(name)]
            wrong = [name for name in fields if name not in right]
            correct += len(right)
            compared += len(fields)
            suffix = f"  wrong: {wrong}" if wrong else ""
            print(f"  accuracy: {len(right)}/{len(fields)}{suffix}")
    if images:
        print(f"\n{len(images)} image(s), {total_seconds / len(images):.2f} s per image")
    if compared:
        print(f"field accuracy: {correct}/{compared} = {correct / compared:.1%}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.ocr.try", description=__doc__)
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument("--slot", type=int, choices=(1, 2), default=1)
    parser.add_argument("--truth", type=Path, default=None, help="generator ground_truth.jsonl")
    args = parser.parse_args(argv)
    return asyncio.run(_run(args.images, args.slot, args.truth))


if __name__ == "__main__":
    sys.exit(main())
