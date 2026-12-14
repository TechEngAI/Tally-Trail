"""BE-12: the EXTRACT job end to end (fake OCR), idempotency, retries, invalid reads, GET fields."""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.db.enums import JobStatus, UploadStatus
from app.db.models import Extraction, Job, LedgerEntry, PollingUnit, Upload, UploadField
from app.ocr.client import FakeOcrClient, OcrClient, OcrRead, image_digest, parse_output
from app.ocr.prompt import PROMPT_VERSION
from app.ocr.words import to_words_upper
from app.services.extraction import run_extraction, use_ocr_clients
from app.worker import registry
from app.worker.handlers import extract as extract_handler
from app.worker.kinds import JobKind
from app.worker.queue import MAX_ATTEMPTS, enqueue
from app.worker.runner import Runner
from tests.capture import clean_jpeg
from tests.db import get_sessionmaker
from tests.factories import make_election, make_org
from tests.integration.test_uploads import Officer, make_officer, upload_ok

PU = "SIM-00012"
LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)
TYPED = {"pu_code": PU, "accredited": 300, "total_valid": 292, "rejected": 8, "total_cast": 300}
VOTES = {"votes_A": 63, "votes_B": 71, "votes_C": 69, "votes_D": 30, "votes_E": 59}


@pytest.fixture(autouse=True)
def extract_registered() -> Iterator[None]:
    """Make sure EXTRACT has its handler (re-register if another test removed it)."""
    if registry.get(JobKind.EXTRACT) is None:
        registry.register(JobKind.EXTRACT, on_final_failure=extract_handler.on_final_failure)(
            extract_handler.extract
        )
    yield


async def registered_on_file(pu_id: str = PU) -> int:
    async with get_sessionmaker()() as session:
        value = await session.scalar(
            select(PollingUnit.registered_voters).where(PollingUnit.pu_id == pu_id)
        )
    assert value is not None
    return int(value)


async def truth_for(image: bytes) -> dict[str, dict[str, Any]]:
    """Ground truth for one sheet that agrees with the officer's typed totals."""
    figures = {
        "registered": await registered_on_file(),
        "accredited": 300,
        **VOTES,
        "rejected": 8,
        "total_valid": 292,
        "total_cast": 300,
    }
    words = {name: to_words_upper(value) for name, value in figures.items()}
    return {image_digest(image): {"fields": {"pu_code": PU, **figures}, "words": words}}


class StaticClient:
    """Always returns the same read (or an error read) for any image."""

    def __init__(self, read: OcrRead) -> None:
        self._read = read
        self.provider = read.provider
        self.model = read.model
        self.prompt_version = read.prompt_version
        self.calls = 0

    async def read(self, image: bytes, content_type: str) -> OcrRead:
        self.calls += 1
        return self._read


def error_read(error: str) -> OcrRead:
    return OcrRead(
        provider="groq",
        model="vision-test",
        prompt_version=PROMPT_VERSION,
        raw={},
        result=None,
        error=error,
    )


def runner() -> Runner:
    return Runner(get_sessionmaker(), concurrency=1, poll_seconds=0.05)


async def make_job_ready() -> None:
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Job).where(Job.status == JobStatus.PENDING).values(run_after=LONG_AGO)
        )


async def load(upload_id: uuid.UUID) -> tuple[Upload, list[UploadField], list[Extraction]]:
    async with get_sessionmaker()() as session:
        upload = await session.get(Upload, upload_id)
        fields = (
            await session.scalars(select(UploadField).where(UploadField.upload_id == upload_id))
        ).all()
        reads = (
            await session.scalars(
                select(Extraction)
                .where(Extraction.upload_id == upload_id)
                .order_by(Extraction.read_no)
            )
        ).all()
    assert upload is not None
    return upload, list(fields), list(reads)


async def extraction_entries(upload_id: uuid.UUID) -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.event_type == "EXTRACTION")
            .order_by(LedgerEntry.seq)
        )
        return [r for r in rows if r.payload.get("upload_id") == str(upload_id)]


async def jobs(kind: JobKind) -> list[Job]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(select(Job).where(Job.kind == kind.value).order_by(Job.id))
        return list(rows)


@pytest.fixture
async def officer(client: AsyncClient) -> Officer:
    return await make_officer(client, await make_org(), await make_election(phase="POLLING"))


async def uploaded(client: AsyncClient, officer: Officer, image: bytes) -> uuid.UUID:
    body = await upload_ok(client, officer, image)
    return uuid.UUID(body["upload"]["id"])


# ---- end to end --------------------------------------------------------------------------------


async def test_extract_job_end_to_end_with_fake_ocr(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg(1)
    upload_id = await uploaded(client, officer, image)
    truth = await truth_for(image)

    with use_ocr_clients(
        FakeOcrClient(truth, model="fake-1"), FakeOcrClient(truth, model="fake-2")
    ):
        assert await runner().run_once()

    upload, fields, reads = await load(upload_id)
    assert upload.status == UploadStatus.EXTRACTED
    assert len(fields) == 11
    assert all(f.verified and f.confidence == "HIGH" for f in fields)
    assert {f.field: f.final_value for f in fields}["pu_code"] == 12
    assert [(r.read_no, r.model_name, r.schema_valid) for r in reads] == [
        (1, "fake/fake-1", True),
        (2, "fake/fake-2", True),
    ]
    assert reads[0].prompt_version == PROMPT_VERSION

    [entry] = await extraction_entries(upload_id)
    assert entry.actor == "system"
    payload = entry.payload
    assert payload["read_models"] == ["fake/fake-1", "fake/fake-2"]
    assert payload["prompt_version"] == PROMPT_VERSION
    assert (payload["verified"], payload["low"]) == (11, 0)
    assert payload["fields"]["votes_A"] == {"final": 63, "confidence": "HIGH", "verified": True}
    assert payload["fields"]["pu_code"]["final"] == 12

    [extract_job] = await jobs(JobKind.EXTRACT)
    assert extract_job.status == JobStatus.DONE
    [checks_job] = await jobs(JobKind.RUN_CHECKS)
    assert checks_job.status == JobStatus.PENDING
    assert checks_job.payload == {"upload_id": str(upload_id)}


async def test_get_upload_returns_fields_as_the_contract_shows(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg(2)
    upload_id = await uploaded(client, officer, image)
    before = await client.get(f"/api/v1/uploads/{upload_id}", headers=officer.headers)
    assert before.json()["fields"] == []  # [] until EXTRACTED

    truth = await truth_for(image)
    with use_ocr_clients(FakeOcrClient(truth), FakeOcrClient(truth)):
        assert await runner().run_once()

    response = await client.get(f"/api/v1/uploads/{upload_id}", headers=officer.headers)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "EXTRACTED"
    fields = body["fields"]
    assert [f["field"] for f in fields] == [
        "pu_code", "registered", "accredited", "votes_A", "votes_B", "votes_C", "votes_D",
        "votes_E", "rejected", "total_valid", "total_cast",
    ]  # fmt: skip
    by_name = {f["field"]: f for f in fields}
    assert by_name["accredited"] == {
        "field": "accredited", "read1": 300, "read2": 300, "words": 300, "typed": 300,
        "final": 300, "confidence": "HIGH", "verified": True,
    }  # fmt: skip
    assert by_name["votes_A"] == {
        "field": "votes_A", "read1": 63, "read2": 63, "words": 63, "typed": None,
        "final": 63, "confidence": "HIGH", "verified": True,
    }  # fmt: skip
    assert by_name["pu_code"] == {
        "field": "pu_code", "read1": PU, "read2": PU, "words": None, "typed": PU,
        "final": PU, "confidence": "HIGH", "verified": True,
    }  # fmt: skip


# ---- idempotency -------------------------------------------------------------------------------


async def test_extract_job_idempotent(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg(3)
    upload_id = await uploaded(client, officer, image)
    truth = await truth_for(image)
    read1, read2 = FakeOcrClient(truth), FakeOcrClient(truth)
    payload = {"upload_id": str(upload_id)}

    snapshots = []
    with use_ocr_clients(read1, read2):
        for _ in range(2):
            async with get_sessionmaker()() as session, session.begin():
                await run_extraction(session, payload)
            _upload, fields, reads = await load(upload_id)
            snapshots.append(
                (
                    sorted(
                        (f.field, f.read1_value, f.read2_value, f.final_value, f.verified)
                        for f in fields
                    ),
                    [(r.read_no, r.schema_valid) for r in reads],
                )
            )
    assert snapshots[0] == snapshots[1]
    assert (read1.calls, read2.calls) == (1, 1)  # the rerun saw EXTRACTED and stopped
    assert len(await extraction_entries(upload_id)) == 1
    assert len(await jobs(JobKind.RUN_CHECKS)) == 1


# ---- failures ----------------------------------------------------------------------------------


async def test_transport_errors_retry_then_fail_marks_upload_failed(
    client: AsyncClient, officer: Officer
) -> None:
    upload_id = await uploaded(client, officer, clean_jpeg(4))
    timeout, overloaded = error_read("timeout after 60 s"), error_read("HTTP 503 from provider")

    with use_ocr_clients(StaticClient(timeout), StaticClient(overloaded)):
        for attempt in range(1, MAX_ATTEMPTS + 1):
            await make_job_ready()
            assert await runner().run_once()
            [extract_job] = await jobs(JobKind.EXTRACT)
            upload, fields, reads = await load(upload_id)
            if attempt < MAX_ATTEMPTS:
                assert extract_job.status == JobStatus.PENDING
                assert extract_job.attempts == attempt
                assert upload.status == UploadStatus.QUEUED  # the failed run rolled back
                assert (fields, reads) == ([], [])
                assert await extraction_entries(upload_id) == []

    assert extract_job.status == JobStatus.FAILED
    assert extract_job.last_error is not None
    assert extract_job.last_error.startswith("OcrTransportError")
    assert upload.status == UploadStatus.FAILED
    [entry] = await extraction_entries(upload_id)
    assert entry.payload == {
        "upload_id": str(upload_id),
        "failed": True,
        "error": "OcrTransportError",
    }
    assert await jobs(JobKind.RUN_CHECKS) == []

    response = await client.get(f"/api/v1/uploads/{upload_id}", headers=officer.headers)
    assert (response.json()["status"], response.json()["fields"]) == ("FAILED", [])


async def test_one_transport_error_is_not_retried_and_reads_as_absent(
    client: AsyncClient, officer: Officer
) -> None:
    image = clean_jpeg(5)
    upload_id = await uploaded(client, officer, image)
    truth = await truth_for(image)
    with use_ocr_clients(FakeOcrClient(truth), StaticClient(error_read("HTTP 429 from provider"))):
        assert await runner().run_once()
    upload, fields, reads = await load(upload_id)
    assert upload.status == UploadStatus.EXTRACTED
    assert all(f.confidence == "LOW" and not f.verified for f in fields)
    assert [r.schema_valid for r in reads] == [True, False]
    assert reads[1].output == {"error": "HTTP 429 from provider"}


async def test_schema_invalid_read_treated_as_absent(client: AsyncClient, officer: Officer) -> None:
    image = clean_jpeg(6)
    upload_id = await uploaded(client, officer, image)
    truth = await truth_for(image)
    good = (await FakeOcrClient(truth).read(image, "image/jpeg")).raw
    invalid_raw, result, error = parse_output(json.dumps({**good, "verdict": "valid"}))
    assert result is None and error is not None
    invalid = OcrRead(
        provider="groq",
        model="vision-test",
        prompt_version=PROMPT_VERSION,
        raw=invalid_raw,
        result=None,
        error=error,
    )
    first: OcrClient = StaticClient(invalid)

    with use_ocr_clients(first, FakeOcrClient(truth)):
        assert await runner().run_once()

    upload, fields, reads = await load(upload_id)
    assert upload.status == UploadStatus.EXTRACTED  # not retried: a bad read is not transport
    [extract_job] = await jobs(JobKind.EXTRACT)
    assert extract_job.status == JobStatus.DONE
    assert [r.schema_valid for r in reads] == [False, True]
    assert reads[0].output["verdict"] == "valid"  # kept for audit, never trusted
    assert all(f.confidence == "LOW" and not f.verified and f.final_value is None for f in fields)
    assert all(f.read1_value is None for f in fields)
    [entry] = await extraction_entries(upload_id)
    assert (entry.payload["verified"], entry.payload["low"]) == (0, 11)


async def test_missing_upload_fails_permanently_without_marking() -> None:
    async with get_sessionmaker()() as session, session.begin():
        await enqueue(session, JobKind.EXTRACT, {"upload_id": str(uuid.uuid4())})
    assert await runner().run_once()
    [extract_job] = await jobs(JobKind.EXTRACT)
    assert extract_job.status == JobStatus.FAILED
    assert extract_job.attempts == 1
