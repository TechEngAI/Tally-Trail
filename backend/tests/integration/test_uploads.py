"""BE-10: POST /uploads (ordered checks, receipt, ledger, job), image links, upload reads."""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from sqlalchemy import func, select, update

from app.core.canonical import canonical_json
from app.core.link_tokens import make_link_token
from app.core.time import utcnow
from app.db.enums import FlagSeverity, JobStatus, OrgType, UserRole
from app.db.models import Device, Election, Flag, Job, LedgerEntry, Organization, UnitClosure, User
from app.ledger import keys
from app.ledger.verify import verify_ed25519
from app.services import storage
from tests.capture import (
    clean_jpeg,
    jpeg_with_gps,
    make_capture,
    make_device_key,
    png_bytes,
    post_upload,
    sha256_hex,
    sign_capture,
)
from tests.db import get_sessionmaker
from tests.factories import (
    DEFAULT_PASSWORD,
    DEFAULT_PIN,
    auth_header,
    login,
    make_assignment,
    make_device,
    make_election,
    make_org,
    make_user,
)

UPLOADS = "/api/v1/uploads"
ORG_UPLOADS = "/api/v1/org/uploads"
PU = "SIM-00012"
DETAIL_KEYS = {
    "id", "pu_id", "source", "uploader", "status", "is_late", "server_received_at", "device_time",
    "image_sha256", "image_url", "typed", "fields", "flags",
}  # fmt: skip
RECEIPT_KEYS = {
    "upload_id", "election_id", "pu_id", "image_sha256", "client_capture_id", "uploader",
    "server_received_at", "ledger_seq", "ledger_entry_hash",
}  # fmt: skip


@dataclass
class Officer:
    user: User
    org: Organization
    election: Election
    key: ec.EllipticCurvePrivateKey
    fingerprint: str
    headers: dict[str, str]

    def capture(self, image: bytes, pu_id: str = PU, **overrides: Any) -> dict[str, Any]:
        return make_capture(self.election.id, pu_id, image, self.fingerprint, **overrides)

    def sign(self, capture: dict[str, Any]) -> str:
        return sign_capture(self.key, capture)


async def make_officer(
    client: AsyncClient, org: Organization, election: Election, pu_id: str = PU
) -> Officer:
    user = await make_user(org, UserRole.OFFICER)
    await make_assignment(user, pu_id, election)
    key, jwk, fingerprint = make_device_key()
    await make_device(user, fingerprint=fingerprint, public_key_jwk=jwk)
    headers = auth_header(await login(client, user.phone or "", DEFAULT_PIN))
    return Officer(user, org, election, key, fingerprint, headers)


@pytest.fixture
async def org() -> Organization:
    return await make_org(OrgType.INEC)


@pytest.fixture
async def election() -> Election:
    return await make_election(phase="POLLING")


@pytest.fixture
async def officer(client: AsyncClient, org: Organization, election: Election) -> Officer:
    return await make_officer(client, org, election)


async def upload_ok(
    client: AsyncClient, officer: Officer, image: bytes | None = None, **kw: Any
) -> Any:
    image = image or clean_jpeg()
    capture = officer.capture(image, **kw)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 201, response.text
    return response.json()


def error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


async def ledger(event_type: str) -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        result = await session.execute(
            select(LedgerEntry)
            .where(LedgerEntry.event_type == event_type)
            .order_by(LedgerEntry.seq)
        )
        return list(result.scalars())


# ---- the happy path ----------------------------------------------------------------------------


async def test_valid_upload_returns_201_receipt_that_verifies(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"upload", "receipt"}
    upload = body["upload"]
    assert set(upload) == {"id", "pu_id", "source", "status", "is_late", "server_received_at"}
    assert (upload["pu_id"], upload["source"], upload["status"], upload["is_late"]) == (
        PU, "INEC", "QUEUED", False,
    )  # fmt: skip

    envelope = body["receipt"]
    receipt = envelope["receipt"]
    assert set(receipt) == RECEIPT_KEYS
    assert receipt["upload_id"] == upload["id"]
    assert receipt["uploader"] == officer.user.pseudonym
    assert receipt["image_sha256"] == sha256_hex(image)
    assert envelope["key_id"] == keys.key_id()
    assert verify_ed25519(
        keys.public_key_b64url(), canonical_json(receipt), envelope["server_signature"]
    )
    (entry,) = await ledger("UPLOAD")
    assert receipt["ledger_seq"] == entry.seq
    assert receipt["ledger_entry_hash"] == entry.entry_hash


async def test_upload_enqueues_extract_job(client: AsyncClient, officer: Officer) -> None:
    body = await upload_ok(client, officer)
    async with get_sessionmaker()() as session:
        jobs = (await session.execute(select(Job))).scalars().all()
    assert [(j.kind, j.payload, j.status) for j in jobs] == [
        ("EXTRACT", {"upload_id": body["upload"]["id"]}, JobStatus.PENDING)
    ]


async def test_upload_writes_ledger_upload_without_secrets(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    signature = officer.sign(capture)
    response = await post_upload(client, officer.headers, image, capture, signature)
    (entry,) = await ledger("UPLOAD")
    assert entry.actor == officer.user.pseudonym
    assert set(entry.payload) == {
        "upload_id", "election_id", "pu_id", "source", "image_sha256", "image_phash",
        "client_capture_id", "typed", "is_late", "key_fingerprint", "device_time",
    }  # fmt: skip
    assert entry.payload["upload_id"] == response.json()["upload"]["id"]
    assert entry.payload["typed"] == capture["typed"]
    assert len(entry.payload["image_phash"]) == 16
    text = json.dumps(entry.payload)
    assert signature not in text
    assert officer.user.display_name not in text


async def test_png_upload_is_accepted(client: AsyncClient, officer: Officer) -> None:
    image = png_bytes()
    capture = officer.capture(image)
    response = await post_upload(
        client, officer.headers, image, capture, officer.sign(capture), "image/png"
    )
    assert response.status_code == 201, response.text


# ---- one test per check, in order --------------------------------------------------------------


async def test_check_1_rate_limited(client: AsyncClient, officer: Officer) -> None:
    for _ in range(30):
        response = await client.post(UPLOADS, headers=officer.headers, data={"capture": "{}"})
        assert response.status_code != 429
    response = await client.post(UPLOADS, headers=officer.headers, data={"capture": "{}"})
    assert response.status_code == 429
    assert error(response)["code"] == "RATE_LIMITED"
    assert "retry-after" in response.headers


async def test_check_2_not_polling_is_election_not_active(
    client: AsyncClient, org: Organization
) -> None:
    election = await make_election(phase="FROZEN")
    officer = await make_officer(client, org, election)
    image = clean_jpeg()
    capture = officer.capture(image)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 409
    assert error(response)["code"] == "ELECTION_NOT_ACTIVE"


async def test_check_3_bad_capture_is_422_with_path(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    capture["typed"]["accredited"] = -1
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "capture.typed.accredited"
    assert await ledger("UPLOAD_REJECTED") == []  # before step 4: not recorded


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"unexpected": 1}, "capture.unexpected"),
        ({"version": 2}, "capture.version"),
        ({"pu_id": "SIM-12"}, "capture.pu_id"),
        ({"image_sha256": "ABC"}, "capture.image_sha256"),
        ({"device_time": "2026-12-14T13:40:01"}, "capture.device_time"),
    ],
)
async def test_capture_is_strict(
    client: AsyncClient, officer: Officer, change: dict[str, Any], field: str
) -> None:
    image = clean_jpeg()
    capture = {**officer.capture(image), **change}
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == field


async def test_float_count_in_capture_is_rejected(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    text = json.dumps(capture).replace('"accredited": 300', '"accredited": 300.0')
    response = await post_upload(client, officer.headers, image, text, "sig")
    assert response.status_code == 422


async def test_check_4_revoked_device_is_device_revoked(
    client: AsyncClient, officer: Officer
) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Device).where(Device.user_id == officer.user.id).values(revoked_at=utcnow())
        )
    image = clean_jpeg()
    capture = officer.capture(image)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 403
    assert error(response)["code"] == "DEVICE_REVOKED"


async def test_check_4_unknown_fingerprint_is_device_revoked(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg()
    capture = officer.capture(image, key_fingerprint="some-other-key")
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert error(response)["code"] == "DEVICE_REVOKED"


async def test_check_5_wrong_signature_is_signature_invalid(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    other_key, _, _ = make_device_key()
    response = await post_upload(
        client, officer.headers, image, capture, sign_capture(other_key, capture)
    )
    assert response.status_code == 400
    assert error(response)["code"] == "SIGNATURE_INVALID"


async def test_check_6_image_edited_after_signing(client: AsyncClient, officer: Officer) -> None:
    signed_image, sent_image = clean_jpeg(1), clean_jpeg(2)
    capture = officer.capture(signed_image)
    response = await post_upload(
        client, officer.headers, sent_image, capture, officer.sign(capture)
    )
    assert response.status_code == 400
    assert error(response)["code"] == "SIGNATURE_INVALID"


async def test_check_7_image_over_8_mb_is_image_invalid(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg() + b"\x00" * (8 * 1024 * 1024)
    capture = officer.capture(image)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 400
    assert error(response)["code"] == "IMAGE_INVALID"


async def test_check_7_not_an_image_is_image_invalid(client: AsyncClient, officer: Officer) -> None:
    image = b"this is not a picture of a result sheet"
    capture = officer.capture(image)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 400
    assert error(response)["code"] == "IMAGE_INVALID"


async def test_check_7_truncated_jpeg_is_image_invalid(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg()[:200]
    capture = officer.capture(image)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert error(response)["code"] == "IMAGE_INVALID"


async def test_check_7_exif_gps_is_metadata_present(client: AsyncClient, officer: Officer) -> None:
    image = jpeg_with_gps()
    capture = officer.capture(image)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 400
    assert error(response)["code"] == "METADATA_PRESENT"


async def test_check_8_other_unit_is_not_assigned(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg()
    capture = officer.capture(image, pu_id="SIM-00013", typed={**officer.capture(image)["typed"]})
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 403
    assert error(response)["code"] == "NOT_ASSIGNED"


async def test_check_9_duplicate_image_same_unit(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg()
    await upload_ok(client, officer, image)
    capture = officer.capture(image)  # new client_capture_id, same image and unit
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 409
    assert error(response)["code"] == "DUPLICATE_IMAGE"


async def test_check_order_first_failure_wins(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg()
    capture = officer.capture(image, pu_id="SIM-00099")  # also unassigned
    other_key, _, _ = make_device_key()
    response = await post_upload(
        client, officer.headers, image, capture, sign_capture(other_key, capture)
    )
    assert error(response)["code"] == "SIGNATURE_INVALID"


async def test_rejection_writes_upload_rejected_even_though_request_failed(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    other_key, _, _ = make_device_key()
    signature = sign_capture(other_key, capture)
    response = await post_upload(client, officer.headers, image, capture, signature)
    assert response.status_code == 400
    (entry,) = await ledger("UPLOAD_REJECTED")
    assert entry.actor == officer.user.pseudonym
    assert entry.payload == {
        "error_code": "SIGNATURE_INVALID",
        "pu_id": PU,
        "key_fingerprint": officer.fingerprint,
        "client_capture_id": capture["client_capture_id"],
    }
    assert signature not in json.dumps(entry.payload)
    assert await ledger("UPLOAD") == []
    async with get_sessionmaker()() as session:
        assert await session.scalar(select(func.count()).select_from(Job)) == 0


# ---- idempotency, duplicates, lateness, canonicalisation, storage -----------------------------


async def test_retry_with_same_client_capture_id_returns_200_same_receipt(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    signature = officer.sign(capture)
    first = await post_upload(client, officer.headers, image, capture, signature)
    retry = await post_upload(client, officer.headers, image, capture, signature)
    assert first.status_code == 201
    assert retry.status_code == 200
    assert retry.json() == first.json()
    assert len(await ledger("UPLOAD")) == 1
    async with get_sessionmaker()() as session:
        assert await session.scalar(select(func.count()).select_from(Job)) == 1


async def test_same_image_other_unit_accepted(
    client: AsyncClient, org: Organization, election: Election, officer: Officer
) -> None:
    second = await make_officer(client, org, election, "SIM-00013")
    image = clean_jpeg()
    await upload_ok(client, officer, image)
    capture = second.capture(image, pu_id="SIM-00013")
    response = await post_upload(client, second.headers, image, capture, second.sign(capture))
    assert response.status_code == 201, response.text


async def test_upload_after_closure_is_late(
    client: AsyncClient, officer: Officer, election: Election
) -> None:
    async with get_sessionmaker()() as session, session.begin():
        session.add(UnitClosure(election_id=election.id, pu_id=PU, closed_at=utcnow()))
    body = await upload_ok(client, officer)
    assert body["upload"]["is_late"] is True
    (entry,) = await ledger("UPLOAD")
    assert entry.payload["is_late"] is True


async def test_upload_after_automatic_reveal_is_late(
    client: AsyncClient, officer: Officer, election: Election
) -> None:
    # Auto-revealed: revealed_at set, never closed by an officer (contract v1.8 §8).
    async with get_sessionmaker()() as session, session.begin():
        session.add(
            UnitClosure(election_id=election.id, pu_id=PU, revealed_at=utcnow(), auto_revealed=True)
        )
    body = await upload_ok(client, officer)
    assert body["upload"]["is_late"] is True
    (entry,) = await ledger("UPLOAD")
    assert entry.payload["is_late"] is True


async def test_upload_before_closure_is_not_late(client: AsyncClient, officer: Officer) -> None:
    body = await upload_ok(client, officer)
    assert body["upload"]["is_late"] is False


async def test_signature_independent_of_key_order_and_whitespace(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    signature = officer.sign(capture)  # over the canonical form
    reordered = dict(reversed(list(capture.items())))
    text = json.dumps(reordered, indent=4)
    response = await post_upload(client, officer.headers, image, text, signature)
    assert response.status_code == 201, response.text


async def test_stored_bytes_identical_to_sent(
    client: AsyncClient, officer: Officer, election: Election
) -> None:
    image = clean_jpeg()
    body = await upload_ok(client, officer, image)
    path = storage.image_path(election.id, PU, uuid.UUID(body["upload"]["id"]), "image/jpeg")
    stored = path.read_bytes()
    assert stored == image
    assert sha256_hex(stored) == body["receipt"]["receipt"]["image_sha256"]


# ---- image links -------------------------------------------------------------------------------


async def test_image_link_works_then_expires(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg()
    upload_id = (await upload_ok(client, officer, image))["upload"]["id"]
    detail = (await client.get(f"{UPLOADS}/{upload_id}", headers=officer.headers)).json()
    link = await client.get(detail["image_url"])  # no Authorization: the token is the authority
    assert link.status_code == 200
    assert link.content == image
    assert link.headers["content-type"] == "image/jpeg"
    assert link.headers["cache-control"] == "private, no-store"

    expired = make_link_token("img", uuid.UUID(upload_id), ttl_seconds=-1)
    response = await client.get(f"{UPLOADS}/{upload_id}/image", params={"token": expired})
    assert response.status_code == 404
    other = make_link_token("img", uuid.uuid4())
    assert (
        await client.get(f"{UPLOADS}/{upload_id}/image", params={"token": other})
    ).status_code == 404
    wrong_purpose = make_link_token("export", uuid.UUID(upload_id))
    assert (
        await client.get(f"{UPLOADS}/{upload_id}/image", params={"token": wrong_purpose})
    ).status_code == 404
    assert (await client.get(f"{UPLOADS}/{upload_id}/image")).status_code == 404


async def test_access_token_rejected_as_link_token(client: AsyncClient, officer: Officer) -> None:
    upload_id = (await upload_ok(client, officer))["upload"]["id"]
    access_token = officer.headers["Authorization"].removeprefix("Bearer ")
    response = await client.get(f"{UPLOADS}/{upload_id}/image", params={"token": access_token})
    assert response.status_code == 404
    link = make_link_token("img", uuid.UUID(upload_id))
    me = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {link}"})
    assert me.status_code == 401


# ---- reads -------------------------------------------------------------------------------------


async def test_get_upload_visible_to_uploader_and_own_admin_only(
    client: AsyncClient, org: Organization, election: Election, officer: Officer
) -> None:
    upload_id = (await upload_ok(client, officer))["upload"]["id"]
    url = f"{UPLOADS}/{upload_id}"

    mine = await client.get(url, headers=officer.headers)
    assert mine.status_code == 200
    detail = mine.json()
    assert set(detail) == DETAIL_KEYS
    assert detail["uploader"] == officer.user.pseudonym
    assert detail["typed"] == {
        "pu_code": PU, "accredited": 300, "total_valid": 292, "rejected": 8, "total_cast": 300,
    }  # fmt: skip
    assert detail["fields"] == [] and detail["flags"] == []

    admin = await make_user(org, UserRole.ORG_ADMIN)
    admin_headers = auth_header(await login(client, admin.email or "", DEFAULT_PASSWORD))
    assert (await client.get(url, headers=admin_headers)).status_code == 200

    colleague = await make_officer(client, org, election, "SIM-00013")
    assert (await client.get(url, headers=colleague.headers)).status_code == 404
    other_admin = await make_user(await make_org(OrgType.OBSERVER), UserRole.ORG_ADMIN)
    other_headers = auth_header(await login(client, other_admin.email or "", DEFAULT_PASSWORD))
    response = await client.get(url, headers=other_headers)
    assert response.status_code == 404
    assert error(response)["code"] == "NOT_FOUND"


async def test_org_uploads_list_filters_and_paginates(
    client: AsyncClient, org: Organization, election: Election, officer: Officer
) -> None:
    second = await make_officer(client, org, election, "SIM-00013")
    first_id = (await upload_ok(client, officer, clean_jpeg(1)))["upload"]["id"]
    second_id = (await upload_ok(client, second, clean_jpeg(2), pu_id="SIM-00013"))["upload"]["id"]
    third_id = (await upload_ok(client, officer, clean_jpeg(3)))["upload"]["id"]

    async with get_sessionmaker()() as session, session.begin():
        for upload_id, pu_id, severity in (
            (first_id, PU, FlagSeverity.HIGH),
            (first_id, PU, FlagSeverity.LOW),
            (second_id, "SIM-00013", FlagSeverity.MEDIUM),
        ):
            session.add(
                Flag(
                    election_id=election.id,
                    pu_id=pu_id,
                    upload_id=uuid.UUID(upload_id),
                    check_code="SUM_IDENTITY",
                    rule_version="1.0.0",
                    severity=severity,
                    details={},
                    explanation="test flag",
                    benign_causes=[],
                )
            )
    admin = await make_user(org, UserRole.ORG_ADMIN)
    headers = auth_header(await login(client, admin.email or "", DEFAULT_PASSWORD))

    page1 = (await client.get(ORG_UPLOADS, params={"limit": 2}, headers=headers)).json()
    page2 = (
        await client.get(
            ORG_UPLOADS, params={"limit": 2, "cursor": page1["next_cursor"]}, headers=headers
        )
    ).json()
    assert len(page1["items"]) == 2 and len(page2["items"]) == 1 and page2["next_cursor"] is None
    items = {i["id"]: i for i in page1["items"] + page2["items"]}
    assert set(items) == {first_id, second_id, third_id}
    assert set(items[first_id]) == {
        "id", "pu_id", "uploader", "status", "is_late", "server_received_at",
        "flag_count", "max_severity",
    }  # fmt: skip
    assert (items[first_id]["flag_count"], items[first_id]["max_severity"]) == (2, "HIGH")
    assert (items[second_id]["flag_count"], items[second_id]["max_severity"]) == (1, "MEDIUM")
    assert (items[third_id]["flag_count"], items[third_id]["max_severity"]) == (0, None)

    flagged = (await client.get(ORG_UPLOADS, params={"has_flags": "true"}, headers=headers)).json()
    assert {i["id"] for i in flagged["items"]} == {first_id, second_id}
    clean = (await client.get(ORG_UPLOADS, params={"has_flags": "false"}, headers=headers)).json()
    assert [i["id"] for i in clean["items"]] == [third_id]
    by_unit = (await client.get(ORG_UPLOADS, params={"pu_id": "SIM-00013"}, headers=headers)).json()
    assert [i["id"] for i in by_unit["items"]] == [second_id]
    queued = (await client.get(ORG_UPLOADS, params={"status": "QUEUED"}, headers=headers)).json()
    assert len(queued["items"]) == 3
    extracted = (
        await client.get(ORG_UPLOADS, params={"status": "EXTRACTED"}, headers=headers)
    ).json()
    assert extracted["items"] == []

    other_admin = await make_user(await make_org(OrgType.OBSERVER), UserRole.ORG_ADMIN)
    other_headers = auth_header(await login(client, other_admin.email or "", DEFAULT_PASSWORD))
    assert (await client.get(ORG_UPLOADS, headers=other_headers)).json()["items"] == []


async def test_upload_without_multipart_is_validation_failed(
    client: AsyncClient, officer: Officer
) -> None:
    response = await client.post(UPLOADS, headers=officer.headers, json={"capture": "{}"})
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "body"


async def test_failed_write_leaves_no_file(
    client: AsyncClient, officer: Officer, election: Election, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import uploads as uploads_service

    async def broken_enqueue(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("queue down")

    monkeypatch.setattr(uploads_service, "enqueue", broken_enqueue)
    image = clean_jpeg()
    capture = officer.capture(image)
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 500
    folder = storage.image_path(election.id, PU, uuid.uuid4(), "image/jpeg").parent
    assert not folder.exists() or list(folder.iterdir()) == []
    assert await ledger("UPLOAD") == []


async def test_typed_counts_are_strict_ints(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg()
    capture = officer.capture(image)
    capture["typed"]["accredited"] = "300"
    response = await post_upload(client, officer.headers, image, capture, officer.sign(capture))
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "capture.typed.accredited"


async def test_device_time_is_kept(client: AsyncClient, officer: Officer) -> None:
    upload_id = (await upload_ok(client, officer))["upload"]["id"]
    detail = (await client.get(f"{UPLOADS}/{upload_id}", headers=officer.headers)).json()
    assert detail["device_time"] == "2026-12-14T13:40:01.000000Z"
    assert detail["server_received_at"].endswith("Z")
