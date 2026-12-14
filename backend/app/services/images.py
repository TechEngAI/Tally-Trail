"""Result-sheet image checks (pure). The server never modifies the bytes it stores.

- Type is sniffed from the bytes (JPEG FF D8 FF, PNG signature); the client's type is ignored.
- Pillow must verify and fully decode the image; at most 40 megapixels.
- Any EXIF at all means METADATA_PRESENT: the phone strips metadata before hashing and signing.
"""

import io
import warnings
from dataclasses import dataclass
from typing import Literal

import imagehash
from PIL import Image, UnidentifiedImageError

from app.core.errors import AppError, ErrorCode

MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8,388,608
MAX_PIXELS = 40_000_000
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

ContentType = Literal["image/jpeg", "image/png"]
EXTENSIONS: dict[str, str] = {"image/jpeg": "jpg", "image/png": "png"}


@dataclass(frozen=True)
class CheckedImage:
    content_type: ContentType
    width: int
    height: int


def image_invalid(issue: str) -> AppError:
    return AppError(
        ErrorCode.IMAGE_INVALID,
        "The image must be a readable JPEG or PNG of at most 8 MB.",
        details=[{"field": "image", "issue": issue}],
    )


def sniff_type(data: bytes) -> ContentType:
    """JPEG or PNG from the leading bytes. Raises IMAGE_INVALID otherwise."""
    if data.startswith(JPEG_MAGIC):
        return "image/jpeg"
    if data.startswith(PNG_MAGIC):
        return "image/png"
    raise image_invalid("not a JPEG or PNG")


def _jpeg_has_exif_segment(data: bytes) -> bool:
    """Walk JPEG marker segments before the image data, looking for APP1 'Exif'."""
    position = 2
    while position + 4 <= len(data) and data[position] == 0xFF:
        marker = data[position + 1]
        if marker in (0xD9, 0xDA):  # end of image / start of scan
            return False
        length = int.from_bytes(data[position + 2 : position + 4], "big")
        if marker == 0xE1 and data[position + 4 : position + 10] == b"Exif\x00\x00":
            return True
        position += 2 + length
    return False


def check_image(data: bytes) -> CheckedImage:
    """Validate an uploaded image. Raises IMAGE_INVALID or METADATA_PRESENT."""
    if len(data) > MAX_IMAGE_BYTES:
        raise image_invalid("larger than 8 MB")
    content_type = sniff_type(data)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                if probe.width * probe.height > MAX_PIXELS:
                    raise image_invalid("larger than 40 megapixels")
                probe.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.load()
                exif = image.getexif()
                has_png_exif = "exif" in image.info
                width, height = image.size
    except AppError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Warning) as exc:
        raise image_invalid("not a readable image") from exc
    if (
        len(exif) > 0
        or has_png_exif
        or (content_type == "image/jpeg" and _jpeg_has_exif_segment(data))
    ):
        raise AppError(
            ErrorCode.METADATA_PRESENT,
            "The image contains EXIF metadata. Strip it on the phone before signing.",
        )
    return CheckedImage(content_type=content_type, width=width, height=height)


def perceptual_hash(data: bytes) -> str:
    """64-bit pHash as 16 lowercase hex characters."""
    with Image.open(io.BytesIO(data)) as image:
        return str(imagehash.phash(image))
