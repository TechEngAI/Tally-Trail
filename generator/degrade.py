"""Photo realism from a seeded RNG: rotation, perspective, brightness/contrast, noise, blur,
JPEG quality. Every random choice comes from the `random.Random` passed in, so the same seed
gives byte-identical output (Pillow's own noise is not seedable, so noise is built from
rng.randbytes). JPEGs are written with no EXIF.
"""

import io
import math
import random
from collections.abc import Sequence

from PIL import Image, ImageFilter

NOISE_TILE = 256
SHEET_SCALE = 0.92  # the sheet fills 92% of the photo
SURFACE = (214, 210, 200)  # table surface around the sheet


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Gaussian elimination for the 8x8 perspective system."""
    n = len(vector)
    rows = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(n):
            if r != col:
                factor = rows[r][col] / rows[col][col]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[col], strict=True)]
    return [rows[i][n] / rows[i][i] for i in range(n)]


def perspective_coefficients(
    source: Sequence[tuple[float, float]], target: Sequence[tuple[float, float]]
) -> list[float]:
    """Coefficients for Image.transform(PERSPECTIVE) mapping output corners to input corners."""
    matrix: list[list[float]] = []
    vector: list[float] = []
    for (x, y), (u, v) in zip(target, source, strict=True):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        vector += [u, v]
    return _solve(matrix, vector)


def _noise(rng: random.Random, size: tuple[int, int]) -> Image.Image:
    tile = Image.frombytes("L", (NOISE_TILE, NOISE_TILE), rng.randbytes(NOISE_TILE * NOISE_TILE))
    noise = Image.new("L", size)
    for x in range(0, size[0], NOISE_TILE):
        for y in range(0, size[1], NOISE_TILE):
            noise.paste(tile, (x, y))
    return Image.merge("RGB", (noise, noise, noise))


def degrade(image: Image.Image, rng: random.Random) -> tuple[Image.Image, int]:
    """Apply photo effects; returns the image and the JPEG quality to save it with.

    Rotation (±3°) and the perspective warp are one bilinear transform (one resample of the
    2-megapixel sheet instead of two); brightness and contrast are one lookup table.
    """
    width, height = image.size
    angle = math.radians(rng.uniform(-3, 3))
    cx, cy = width / 2, height / 2
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    corners = [(0.0, 0.0), (float(width), 0.0), (float(width), float(height)), (0.0, float(height))]
    # The photo is zoomed out a little (sheet on a table) so rotation and warp never push the
    # banners or any written value outside the frame.
    zoom = 1 / SHEET_SCALE
    jitter = 0.015
    moved = []
    for x, y in corners:
        dx, dy = (x - cx) * zoom, (y - cy) * zoom
        rx = cx + dx * cos_a - dy * sin_a
        ry = cy + dx * sin_a + dy * cos_a
        moved.append(
            (rx + rng.uniform(-jitter, jitter) * width, ry + rng.uniform(-jitter, jitter) * height)
        )
    image = image.transform(
        (width, height),
        Image.Transform.PERSPECTIVE,
        perspective_coefficients(moved, corners),
        resample=Image.Resampling.BILINEAR,
        fillcolor=SURFACE,
    )
    brightness, contrast = rng.uniform(0.85, 1.08), rng.uniform(0.85, 1.15)
    lut = [max(0, min(255, round((v * brightness - 128) * contrast + 128))) for v in range(256)]
    image = image.point(lut * len(image.getbands()))
    image = Image.blend(image, _noise(rng, image.size), rng.uniform(0.03, 0.07))
    image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.9)))
    return image, rng.randint(70, 90)


def to_jpeg(image: Image.Image, quality: int) -> bytes:
    """Encode as JPEG with no EXIF or other metadata."""
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "JPEG", quality=quality, optimize=False, subsampling=2)
    return buffer.getvalue()
