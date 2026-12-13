import io
import uuid

import pytest
from PIL import Image

from app.core.errors import AppError
from app.core.link_tokens import link_token_allows, make_link_token
from app.services.images import (
    MAX_IMAGE_BYTES,
    check_image,
    perceptual_hash,
    sniff_type,
)
from tests.capture import clean_jpeg, jpeg_with_gps, png_bytes

# ---- image checks ------------------------------------------------------------------------------


def test_clean_jpeg_and_png_pass() -> None:
    assert check_image(clean_jpeg()).content_type == "image/jpeg"
    assert check_image(png_bytes()).content_type == "image/png"


def test_type_is_sniffed_from_bytes() -> None:
    assert sniff_type(clean_jpeg()) == "image/jpeg"
    assert sniff_type(png_bytes()) == "image/png"
    with pytest.raises(AppError) as excinfo:
        sniff_type(b"GIF89a....")
    assert excinfo.value.code == "IMAGE_INVALID"


def test_over_8_mb_is_invalid() -> None:
    with pytest.raises(AppError) as excinfo:
        check_image(clean_jpeg() + b"\x00" * MAX_IMAGE_BYTES)
    assert excinfo.value.code == "IMAGE_INVALID"


def test_exif_is_metadata_present() -> None:
    with pytest.raises(AppError) as excinfo:
        check_image(jpeg_with_gps())
    assert excinfo.value.code == "METADATA_PRESENT"


def test_png_with_exif_chunk_is_metadata_present() -> None:
    exif = Image.Exif()
    exif[0x010F] = "TestPhone"
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(buffer, "PNG", exif=exif.tobytes())
    with pytest.raises(AppError) as excinfo:
        check_image(buffer.getvalue())
    assert excinfo.value.code == "METADATA_PRESENT"


def test_over_40_megapixels_is_invalid() -> None:
    buffer = io.BytesIO()
    Image.new("1", (7000, 6000)).save(buffer, "PNG")  # 42 MP, tiny file
    with pytest.raises(AppError) as excinfo:
        check_image(buffer.getvalue())
    assert excinfo.value.code == "IMAGE_INVALID"
    assert excinfo.value.details == [{"field": "image", "issue": "larger than 40 megapixels"}]


def test_truncated_image_is_invalid() -> None:
    with pytest.raises(AppError) as excinfo:
        check_image(png_bytes()[:60])
    assert excinfo.value.code == "IMAGE_INVALID"


def test_perceptual_hash_is_16_hex_and_stable() -> None:
    first = perceptual_hash(clean_jpeg(1))
    assert len(first) == 16 and int(first, 16) >= 0
    assert perceptual_hash(clean_jpeg(1)) == first


# ---- link tokens -------------------------------------------------------------------------------


def test_link_token_allows_only_its_purpose_and_resource() -> None:
    resource = uuid.uuid4()
    token = make_link_token("img", resource)
    assert link_token_allows(token, "img", resource)
    assert not link_token_allows(token, "export", resource)
    assert not link_token_allows(token, "img", uuid.uuid4())
    assert not link_token_allows(None, "img", resource)
    assert not link_token_allows("garbage", "img", resource)


def test_expired_link_token_is_refused() -> None:
    resource = uuid.uuid4()
    assert not link_token_allows(make_link_token("img", resource, ttl_seconds=-1), "img", resource)
