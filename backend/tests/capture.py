"""Upload test helpers: device keys, signed capture records, test images, posting uploads.

Signatures use the same format as tests/vectors/device_sig_v1.json: ECDSA P-256 with SHA-256
over the canonical capture bytes, sent as 64-byte low-S r||s, base64url without padding.
"""

import base64
import hashlib
import io
import json
import uuid
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from httpx import AsyncClient, Response
from PIL import Image, ImageDraw

from app.core.canonical import canonical_json
from app.core.device_keys import jwk_thumbprint

P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
UPLOADS = "/api/v1/uploads"


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_device_key() -> tuple[ec.EllipticCurvePrivateKey, dict[str, str], str]:
    """A new P-256 key, its public JWK and its RFC 7638 thumbprint."""
    key = ec.generate_private_key(ec.SECP256R1())
    numbers = key.public_key().public_numbers()
    jwk = {
        "kty": "EC",
        "crv": "P-256",
        "x": _b64u(numbers.x.to_bytes(32, "big")),
        "y": _b64u(numbers.y.to_bytes(32, "big")),
    }
    return key, jwk, jwk_thumbprint(jwk)


def sign_capture(key: ec.EllipticCurvePrivateKey, capture: dict[str, Any]) -> str:
    """Sign canonical(capture) like the phone: DER -> 64-byte low-S r||s, base64url."""
    r, s = decode_dss_signature(key.sign(canonical_json(capture), ec.ECDSA(hashes.SHA256())))
    if s > P256_ORDER // 2:
        s = P256_ORDER - s
    return _b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def _sheet(seed: int) -> Image.Image:
    image = Image.new("RGB", (96, 64), (250, 250, 245))
    draw = ImageDraw.Draw(image)
    for i in range(6):
        y = 6 + i * 9 + seed % 5
        draw.rectangle((8 + (seed * 7 + i * 13) % 40, y, 60 + i * 4, y + 4), fill=(20, 20, 20))
    return image


def clean_jpeg(seed: int = 0) -> bytes:
    """A small JPEG with no EXIF (Pillow writes none unless asked)."""
    buffer = io.BytesIO()
    _sheet(seed).save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def png_bytes(seed: int = 0) -> bytes:
    buffer = io.BytesIO()
    _sheet(seed).save(buffer, "PNG")
    return buffer.getvalue()


def jpeg_with_gps() -> bytes:
    """A JPEG carrying EXIF with a device make and GPS coordinates."""
    exif = Image.Exif()
    exif[0x010F] = "TestPhone"  # Make
    exif[0x8825] = {1: "N", 2: (6.0, 31.0, 0.0), 3: "E", 4: (3.0, 23.0, 0.0)}  # GPSInfo
    buffer = io.BytesIO()
    _sheet(3).save(buffer, "JPEG", quality=85, exif=exif.tobytes())
    return buffer.getvalue()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_capture(
    election_id: uuid.UUID, pu_id: str, image: bytes, fingerprint: str, **overrides: Any
) -> dict[str, Any]:
    """A valid capture record for `image` (override any key)."""
    capture: dict[str, Any] = {
        "version": 1,
        "client_capture_id": str(uuid.uuid4()),
        "election_id": str(election_id),
        "pu_id": pu_id,
        "image_sha256": sha256_hex(image),
        "typed": {
            "pu_code": pu_id,
            "accredited": 300,
            "total_valid": 292,
            "rejected": 8,
            "total_cast": 300,
        },
        "device_time": "2026-12-14T13:40:01.000000Z",
        "key_fingerprint": fingerprint,
    }
    capture.update(overrides)
    return capture


async def post_upload(
    client: AsyncClient,
    headers: dict[str, str],
    image: bytes,
    capture: dict[str, Any] | str,
    signature: str,
    content_type: str = "image/jpeg",
) -> Response:
    """POST /uploads as multipart (capture given as a dict is sent as compact JSON)."""
    capture_text = capture if isinstance(capture, str) else json.dumps(capture)
    return await client.post(
        UPLOADS,
        headers=headers,
        data={"capture": capture_text, "signature": signature},
        files={"image": ("sheet", image, content_type)},
    )
