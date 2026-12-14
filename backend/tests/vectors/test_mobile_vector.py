"""Verify a signature emitted by the mobile app with the backend implementation."""

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from app.core.canonical import canonical_json
from app.core.device_keys import jwk_thumbprint, verify_device_signature

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
MOBILE_VECTOR_PATH = REPOSITORY_ROOT / "mobile" / "vector-out.json"
FROZEN_VECTOR_PATH = Path(__file__).with_name("device_sig_v1.json")


@pytest.mark.skipif(not MOBILE_VECTOR_PATH.exists(), reason="mobile vector has not been emitted")
def test_mobile_signature_verifies_with_backend() -> None:
    mobile_vector: dict[str, Any] = json.loads(MOBILE_VECTOR_PATH.read_text(encoding="utf-8"))
    frozen_vector: dict[str, Any] = json.loads(FROZEN_VECTOR_PATH.read_text(encoding="utf-8"))
    message_b64 = mobile_vector["message_b64"]
    message = base64.urlsafe_b64decode(message_b64 + "=" * (-len(message_b64) % 4))

    assert message == canonical_json(frozen_vector["capture"])
    assert jwk_thumbprint(mobile_vector["jwk"]) == mobile_vector["thumbprint"]
    assert verify_device_signature(mobile_vector["jwk"], message, mobile_vector["signature"])
