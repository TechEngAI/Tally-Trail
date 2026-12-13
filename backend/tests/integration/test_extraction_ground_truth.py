"""BE-12 ground-truth run: 50 AI-01 sheets through the EXTRACT job with FakeOcrClient.

The generator (repo-root generator/, mounted read-only at /generator in the api-test container)
renders SIM-00001..SIM-00050 INEC copies; ground truth comes from its ground_truth.jsonl.
"""

import json
import random
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.db.enums import OrgType, SourceRole, UploadStatus, UserRole
from app.db.models import Election, Upload, UploadField
from app.ocr.client import FakeOcrClient
from app.ocr.schema import FIGURE_FIELDS
from app.services import storage
from app.services.extraction import run_extraction, use_ocr_clients
from app.services.reconcile import pu_code_number
from tests.capture import sha256_hex
from tests.db import get_sessionmaker
from tests.factories import make_assignment, make_device, make_election, make_org, make_user

# Repo root locally; "/" in the api-test container (generator/ and data/ are mounted there).
REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "generator"
UNITS = "SIM-00001..SIM-00050"
MISREAD_RATE = 0.05

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not (GENERATOR / "cli.py").exists() or not (REPO / "data").is_dir(),
        reason="generator/ or data/ not available (api-test mounts both)",
    ),
]


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Render the 50 INEC sheets once for this module (seed 42) and return ground_truth.jsonl."""
    out = tmp_path_factory.mktemp("generated")
    subprocess.run(  # noqa: S603 - fixed arguments, our own generator
        [
            sys.executable, "-m", "generator",
            "--units", UNITS, "--copies", "INEC", "--seed", "42",
            "--out", str(out), "--data-dir", str(REPO / "data"), "--workers", "4",
        ],
        cwd=REPO,
        check=True,
        capture_output=True,
        timeout=300,
    )  # fmt: skip
    return out / "ground_truth.jsonl"


def records(jsonl: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines() if line]


async def ingest(jsonl: Path) -> dict[str, uuid.UUID]:
    """One INEC upload per sheet, typed totals as the officer would type them (the sheet's)."""
    org = await make_org(OrgType.INEC)
    election: Election = await make_election(phase="POLLING")
    officer = await make_user(org, UserRole.OFFICER)
    assignment = await make_assignment(officer, "SIM-00001", election)
    device = await make_device(officer)
    ids: dict[str, uuid.UUID] = {}
    async with get_sessionmaker()() as session, session.begin():
        for record in records(jsonl):
            image = (jsonl.parent / record["image"]).read_bytes()
            fields = record["fields"]
            upload_id = uuid.uuid4()
            upload = Upload(
                id=upload_id,
                election_id=election.id,
                assignment_id=assignment.id,
                pu_id=record["pu_id"],
                org_id=org.id,
                source=SourceRole.INEC,
                uploader_id=officer.id,
                device_id=device.id,
                client_capture_id=uuid.uuid4(),
                image_path=storage.image_key(election.id, record["pu_id"], upload_id, "image/jpeg"),
                image_content_type="image/jpeg",
                image_sha256=sha256_hex(image),
                image_phash="0" * 16,
                device_signature="test",
                typed_pu_code=fields["pu_code"],
                typed_accredited=fields["accredited"],
                typed_total_valid=fields["total_valid"],
                typed_rejected=fields["rejected"],
                typed_total_cast=fields["total_cast"],
            )
            path = storage.image_path(election.id, record["pu_id"], upload_id, "image/jpeg")
            await storage.write_image(path, image)
            session.add(upload)
            ids[record["image"]] = upload.id
    return ids


async def extract_all(
    ids: dict[str, uuid.UUID], read1: FakeOcrClient, read2: FakeOcrClient
) -> None:
    with use_ocr_clients(read1, read2):
        for upload_id in ids.values():
            async with get_sessionmaker()() as session, session.begin():
                await run_extraction(session, {"upload_id": str(upload_id)})


async def fields_of(upload_id: uuid.UUID) -> dict[str, UploadField]:
    async with get_sessionmaker()() as session:
        upload = await session.get(Upload, upload_id)
        assert upload is not None
        assert upload.status == UploadStatus.EXTRACTED
        rows = await session.scalars(select(UploadField).where(UploadField.upload_id == upload_id))
        return {row.field: row for row in rows}


def truth_value(record: dict[str, Any], field: str) -> int:
    value = record["fields"][field]
    return pu_code_number(value) if field == "pu_code" else int(value)


async def test_ground_truth_every_field_verified(generated: Path) -> None:
    ids = await ingest(generated)
    assert len(ids) == 50
    await extract_all(
        ids, FakeOcrClient.from_ground_truth(generated), FakeOcrClient.from_ground_truth(generated)
    )
    for record in records(generated):
        found = await fields_of(ids[record["image"]])
        assert len(found) == 11
        for field, row in found.items():
            assert row.verified, (record["image"], field)
            assert row.confidence == "HIGH"
            assert row.final_value == truth_value(record, field), (record["image"], field)


async def test_ground_truth_with_misreads_verifies_nothing_wrong(generated: Path) -> None:
    rng = random.Random(12)  # noqa: S311 - test data, not crypto
    every = [(r["image"], f) for r in records(generated) for f in FIGURE_FIELDS]
    chosen = rng.sample(every, round(len(every) * MISREAD_RATE))
    truth = {r["image"]: r for r in records(generated)}
    misreads: dict[str, dict[str, int | None]] = {}
    for image, field in chosen:
        misreads.setdefault(image, {})[field] = truth_value(truth[image], field) + 1

    ids = await ingest(generated)
    await extract_all(
        ids,
        FakeOcrClient.from_ground_truth(generated, misreads=misreads),  # read 1 misreads
        FakeOcrClient.from_ground_truth(generated),
    )
    wrong_verified = []
    for image, upload_id in ids.items():
        found = await fields_of(upload_id)
        for field, row in found.items():
            if field in misreads.get(image, {}):
                assert row.confidence == "LOW", (image, field)
                assert not row.verified and row.final_value is None
            if row.verified and row.final_value != truth_value(truth[image], field):
                wrong_verified.append((image, field))
    assert len(chosen) == 25
    assert wrong_verified == []
