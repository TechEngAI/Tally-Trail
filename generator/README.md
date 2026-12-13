# Synthetic result-sheet generator (Form EC8A-SIM)

Turns the starter CSVs in `data/` into clearly synthetic result-sheet photos (INEC, party, observer and mock
IReV copies) plus an exact `ground_truth.jsonl`, for OCR accuracy checks, cross-copy detection and the demo.

Every image carries **"SIMULATED RESULT SHEET — NOT AN INEC DOCUMENT — SYNTHETIC DATA"** at top and bottom and
the title **Form EC8A-SIM**. There is no INEC logo, coat of arms, real seal or real signature. The generator never
reads `anomaly_labels_HELD_OUT.csv`.

## Run (from the repo root)

```sh
uv run --project generator python -m generator --units SIM-00001..SIM-00050 \
    --copies INEC,PARTY_A,PARTY_B,OBSERVER,IREV --scenario scenarios/demo.json --seed 42 --out generated/
# or: make generate
```

- `--units all | SIM-00001..SIM-00050 | SIM-00001,SIM-00007`
- `--clean` turns off photo effects; `--split test --test-fraction 0.2` marks a fixed held-out set (OCR tuning may
  only look at `train`); `--workers N` sets render processes (default: CPU count).
- Output: `generated/<copy>/<pu_id>.jpg` and `generated/ground_truth.jsonl` (git-ignored).
- Same seed and inputs give byte-identical files: every image has its own RNG seeded by (seed, unit, copy).

## Scenarios

`scenarios/demo.json` holds the seven demo scenarios as per-copy overrides (absolute value, `+n`/`-n`,
`swap_digits`, `words_mismatch`, `reuse_image_of`). Overrides change only the fields they name; a forgery that keeps
the arithmetic consistent lists its total changes too.

## Fonts

Put an OFL-licensed handwriting font (`.ttf`/`.otf`) and its licence file in `generator/fonts/`. Without one, the
generator logs a warning and uses DejaVu Sans if installed, otherwise Pillow's bundled font.

## Tests

```sh
cd generator && uv run pytest
```
