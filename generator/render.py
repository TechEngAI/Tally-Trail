"""Draw a Form EC8A-SIM result sheet: A4 portrait, 1240x1754 px (150 dpi).

Every sheet carries the SIMULATED banner at top and bottom and the form title. There is no
INEC logo, coat of arms, real seal or real signature: the signature boxes hold random scribbles
and the stamp says SIMULATED.
"""

import logging
import math
import random
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from generator.data import Unit
from generator.words import to_words_upper

WIDTH, HEIGHT = 1240, 1754
BANNER = "SIMULATED RESULT SHEET — NOT AN INEC DOCUMENT — SYNTHETIC DATA"
FORM_TITLE = "Form EC8A-SIM"
ELECTION_NAME = "Demo Governorship Election 2026"
FONT_DIR = Path(__file__).resolve().parent / "fonts"
INK = (20, 28, 60)  # blue-black pen
BLACK = (0, 0, 0)

ROWS = (
    ("registered", "Number of registered voters"),
    ("accredited", "Number of accredited voters"),
    ("votes_A", "Votes for Party A"),
    ("votes_B", "Votes for Party B"),
    ("votes_C", "Votes for Party C"),
    ("votes_D", "Votes for Party D"),
    ("votes_E", "Votes for Party E"),
    ("rejected", "Number of rejected votes"),
    ("total_valid", "Total valid votes"),
    ("total_cast", "Total votes cast"),
)
COPY_NAMES = {
    "INEC": "INEC copy",
    "PARTY_A": "Party A agent copy",
    "PARTY_B": "Party B agent copy",
    "PARTY_C": "Party C agent copy",
    "PARTY_D": "Party D agent copy",
    "PARTY_E": "Party E agent copy",
    "OBSERVER": "Observer copy",
    "IREV": "IReV (mock) upload of the INEC copy",
}

logger = logging.getLogger("generator.render")
Font = ImageFont.FreeTypeFont | ImageFont.ImageFont


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class Rendered:
    image: Image.Image
    banners: tuple[Box, Box]  # top and bottom SIMULATED banners


@lru_cache
def _handwriting_path() -> Path | None:
    fonts = sorted(FONT_DIR.glob("*.ttf")) + sorted(FONT_DIR.glob("*.otf"))
    return fonts[0] if fonts else None


@lru_cache
def printed_font(size: int) -> Font:
    """DejaVu Sans if installed, else Pillow's bundled scalable default font."""
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


@lru_cache
def handwriting_font(size: int) -> Font:
    """The OFL handwriting font in generator/fonts/, or the printed fallback (with a warning)."""
    path = _handwriting_path()
    if path is not None:
        return ImageFont.truetype(str(path), size)
    _warn_no_handwriting_font()
    return printed_font(size)


@lru_cache
def _warn_no_handwriting_font() -> None:
    logger.warning("no handwriting font in %s; falling back to the printed font", FONT_DIR)


def _text_box(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, font: Font) -> Box:
    left, top, right, bottom = draw.textbbox(xy, text, font=font)
    return Box(int(left), int(top), int(right), int(bottom))


def _banner(draw: ImageDraw.ImageDraw, y: int) -> Box:
    """The SIMULATED banner, boxed. Em dashes are drawn as rules so no font glyph is needed."""
    font = printed_font(26)
    parts = BANNER.split(" — ")
    dash, gap = 34, 12
    widths = [draw.textlength(part, font=font) for part in parts]
    total = sum(widths) + (len(parts) - 1) * (dash + 2 * gap)
    x = (WIDTH - total) / 2
    left = int(x)
    _, top, _, bottom = draw.textbbox((x, y), BANNER, font=font)
    middle = (top + bottom) / 2
    for index, (part, width) in enumerate(zip(parts, widths, strict=True)):
        draw.text((x, y), part, font=font, fill=BLACK)
        x += width
        if index < len(parts) - 1:
            draw.line((x + gap, middle, x + gap + dash, middle), fill=BLACK, width=3)
            x += dash + 2 * gap
    box = Box(left - 12, int(top) - 8, int(x) + 12, int(bottom) + 8)
    draw.rectangle((box.left, box.top, box.right, box.bottom), outline=BLACK, width=3)
    return box


def _scribble(draw: ImageDraw.ImageDraw, rng: random.Random, box: Box) -> None:
    """Random pen strokes in a box; deliberately not a signature."""
    x = box.left + 20
    y = (box.top + box.bottom) // 2
    points = [(x, y)]
    for _ in range(rng.randint(10, 18)):
        x += rng.randint(8, 22)
        y = max(box.top + 10, min(box.bottom - 10, y + rng.randint(-25, 25)))
        points.append((min(x, box.right - 10), y))
    draw.line(points, fill=INK, width=3, joint="curve")


def _stamp(draw: ImageDraw.ImageDraw, rng: random.Random, centre: tuple[int, int]) -> None:
    radius = 80
    cx, cy = centre[0] + rng.randint(-15, 15), centre[1] + rng.randint(-10, 10)
    colour = (150, 30, 40)
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=colour, width=6)
    draw.ellipse(
        (cx - radius + 14, cy - radius + 14, cx + radius - 14, cy + radius - 14),
        outline=colour,
        width=2,
    )
    font = printed_font(22)
    width = draw.textlength("SIMULATED", font=font)
    draw.text((cx - width / 2, cy - 13), "SIMULATED", font=font, fill=colour)


def render_sheet(
    unit: Unit,
    copy: str,
    fields: dict[str, int | str],
    words: dict[str, str],
    rng: random.Random,
) -> Rendered:
    """Render one clean sheet (no photo effects). `fields` and `words` are what is written on it."""
    image = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(image)
    top_banner = _banner(draw, 30)

    title_font, label_font, small_font = printed_font(44), printed_font(24), printed_font(20)
    draw.text((60, 110), FORM_TITLE, font=title_font, fill=BLACK)
    draw.text(
        (60, 165), "Statement of result of poll from polling unit", font=label_font, fill=BLACK
    )
    draw.text((760, 120), COPY_NAMES.get(copy, copy), font=label_font, fill=BLACK)

    hand = handwriting_font(34)
    header = (
        ("Election", ELECTION_NAME),
        ("State", unit.state),
        ("LGA", unit.lga),
        ("Ward", unit.ward),
        ("Polling unit code", str(fields["pu_code"])),
    )
    y = 220
    for label, value in header:
        draw.text((60, y), f"{label}:", font=label_font, fill=BLACK)
        draw.line((310, y + 34, 1180, y + 34), fill=(120, 120, 120), width=1)
        draw.text((330, y - 4), value, font=hand, fill=INK)
        y += 52

    # Results table: item | figure | in words
    table_top, row_height = y + 20, 72
    columns = (60, 520, 720, 1180)
    draw.rectangle(
        (columns[0], table_top, columns[3], table_top + row_height * (len(ROWS) + 1)),
        outline=BLACK,
        width=3,
    )
    for x in columns[1:3]:
        draw.line((x, table_top, x, table_top + row_height * (len(ROWS) + 1)), fill=BLACK, width=2)
    for heading, x in (("Item", columns[0]), ("Figure", columns[1]), ("In words", columns[2])):
        draw.text((x + 14, table_top + 26), heading, font=label_font, fill=BLACK)
    words_font = handwriting_font(22)
    for index, (field, label) in enumerate(ROWS, start=1):
        row_y = table_top + row_height * index
        draw.line((columns[0], row_y, columns[3], row_y), fill=BLACK, width=2)
        draw.text((columns[0] + 14, row_y + 24), label, font=small_font, fill=BLACK)
        draw.text(
            (columns[1] + 30 + rng.randint(-6, 6), row_y + 18 + rng.randint(-3, 3)),
            str(fields[field]),
            font=hand,
            fill=INK,
        )
        _draw_wrapped(
            draw,
            words[field],
            (columns[2] + 12, row_y + 10),
            columns[3] - columns[2] - 24,
            words_font,
        )

    footer_top = table_top + row_height * (len(ROWS) + 1) + 40
    officer = Box(60, footer_top + 40, 560, footer_top + 170)
    agents = Box(640, footer_top + 40, 1180, footer_top + 170)
    for box, caption in (
        (officer, "Presiding officer (signature)"),
        (agents, "Party agents (signatures)"),
    ):
        draw.rectangle((box.left, box.top, box.right, box.bottom), outline=BLACK, width=2)
        draw.text((box.left, box.top - 32), caption, font=label_font, fill=BLACK)
        _scribble(draw, rng, box)
    # The agents' box holds a second, separate scribble.
    _scribble(draw, rng, Box(agents.left + 260, agents.top, agents.right, agents.bottom))
    draw.text((60, footer_top + 190), "Date: 14 December 2026", font=label_font, fill=BLACK)
    _stamp(draw, rng, (WIDTH - 200, footer_top + 230))
    bottom_banner = _banner(draw, HEIGHT - 80)
    return Rendered(image=image, banners=(top_banner, bottom_banner))


def _draw_wrapped(
    draw: ImageDraw.ImageDraw, text: str, xy: tuple[int, int], width: int, font: Font
) -> None:
    """Up to two lines of words inside a table cell."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    x, y = xy
    for line in lines[:2] if len(lines) <= 2 else [lines[0], " ".join(lines[1:])]:
        draw.text((x, y), line, font=font, fill=INK)
        y += math.ceil(font.size * 1.25) if isinstance(font, ImageFont.FreeTypeFont) else 28


def words_for(fields: dict[str, int | str]) -> dict[str, str]:
    """The amount in words for every numeric row, as written on the sheet."""
    return {field: to_words_upper(int(fields[field])) for field, _ in ROWS}
