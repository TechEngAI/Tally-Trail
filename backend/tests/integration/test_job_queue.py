"""BE-11: job queue, runner, scheduler."""

import asyncio
import logging
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time import utcnow
from app.db.enums import JobStatus
from app.db.models import Job, RateLimitCounter
from app.worker import registry
from app.worker.kinds import JobKind
from app.worker.queue import PermanentJobError, enqueue
from app.worker.runner import Runner
from app.worker.scheduler import Scheduler, default_scheduler
from tests.db import get_sessionmaker

LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)
TEST_KIND = JobKind.COMPARE_UNIT  # no real handler until BE-15; tests install their own


@pytest.fixture
def handler() -> Iterator[Any]:
    """Install a handler for TEST_KIND for one test: `handler(fn)`."""
    previous = registry.get(TEST_KIND)

    def install(fn: registry.Handler) -> registry.Handler:
        registry.unregister(TEST_KIND)
        return registry.register(TEST_KIND)(fn)

    yield install
    registry.unregister(TEST_KIND)
    if previous is not None:
        registry.register(TEST_KIND)(previous)


async def noop(_session: AsyncSession, _payload: dict[str, Any]) -> None:
    return None


async def add_job(kind: JobKind = TEST_KIND, payload: dict[str, Any] | None = None) -> int:
    async with get_sessionmaker()() as session, session.begin():
        job_id = await enqueue(session, kind, payload or {})
    assert job_id is not None
    return job_id


async def job(job_id: int) -> Job:
    async with get_sessionmaker()() as session:
        found = await session.get(Job, job_id)
        assert found is not None
        return found


async def set_job(job_id: int, **values: Any) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(update(Job).where(Job.id == job_id).values(**values))


async def count_jobs(*statuses: JobStatus) -> int:
    async with get_sessionmaker()() as session:
        stmt = select(func.count()).select_from(Job)
        if statuses:
            stmt = stmt.where(Job.status.in_(statuses))
        return int(await session.scalar(stmt) or 0)


def runner(**kwargs: Any) -> Runner:
    return Runner(get_sessionmaker(), **{"concurrency": 1, "poll_seconds": 0.05, **kwargs})


# ---- enqueue -------------------------------------------------------------------------------


async def test_enqueue_is_part_of_caller_transaction() -> None:
    class Abort(Exception):
        pass

    with pytest.raises(Abort):
        async with get_sessionmaker()() as session, session.begin():
            await enqueue(session, TEST_KIND, {"upload_id": "x"})
            raise Abort
    assert await count_jobs() == 0

    async with get_sessionmaker()() as session, session.begin():
        await enqueue(session, TEST_KIND, {"upload_id": "x"})
    assert await count_jobs(JobStatus.PENDING) == 1


async def test_enqueue_requires_transaction_and_clean_payload() -> None:
    async with get_sessionmaker()() as session:
        with pytest.raises(RuntimeError):
            await enqueue(session, TEST_KIND, {})
    async with get_sessionmaker()() as session, session.begin():
        with pytest.raises(ValueError, match="float"):
            await enqueue(session, TEST_KIND, {"score": 0.5})
        with pytest.raises(ValueError, match="secret"):
            await enqueue(session, TEST_KIND, {"token": "x"})


async def test_dedupe_skips_identical_pending_job() -> None:
    async with get_sessionmaker()() as session, session.begin():
        first = await enqueue(session, JobKind.REVEAL_DUE, {}, dedupe=True)
        second = await enqueue(session, JobKind.REVEAL_DUE, {}, dedupe=True)
        other_payload = await enqueue(session, JobKind.REVEAL_DUE, {"x": 1}, dedupe=True)
        no_dedupe = await enqueue(session, JobKind.REVEAL_DUE, {})
    assert first is not None and second is None
    assert other_payload is not None and no_dedupe is not None
    await set_job(first, status=JobStatus.DONE)
    await set_job(no_dedupe, status=JobStatus.DONE)
    async with get_sessionmaker()() as session, session.begin():
        again = await enqueue(session, JobKind.REVEAL_DUE, {}, dedupe=True)
    assert again is not None  # only PENDING jobs count as duplicates


# ---- running, retries, failures ------------------------------------------------------------


async def test_job_runs_once_and_is_done(handler: Any) -> None:
    seen: list[dict[str, Any]] = []

    async def record(_session: AsyncSession, payload: dict[str, Any]) -> None:
        seen.append(payload)

    handler(record)
    job_id = await add_job(payload={"upload_id": "u-1"})
    worker = runner()
    assert await worker.run_once() is True
    assert await worker.run_once() is False
    assert seen == [{"upload_id": "u-1"}]
    done = await job(job_id)
    assert (done.status, done.attempts, done.last_error) == (JobStatus.DONE, 1, None)


async def test_failed_job_retries_with_backoff_then_fails_after_3(handler: Any) -> None:
    async def boom(_session: AsyncSession, _payload: dict[str, Any]) -> None:
        raise RuntimeError("boom")

    handler(boom)
    job_id = await add_job()
    worker = runner()
    for attempt, delay in ((1, 10), (2, 60)):
        before = utcnow()
        assert await worker.run_once() is True
        retried = await job(job_id)
        assert retried.status == JobStatus.PENDING
        assert retried.attempts == attempt
        assert retried.last_error == "RuntimeError: boom"
        expected = before + timedelta(seconds=delay)
        assert abs((retried.run_after - expected).total_seconds()) < 5
        assert await worker.run_once() is False  # not due yet
        await set_job(job_id, run_after=LONG_AGO)

    assert await worker.run_once() is True
    failed = await job(job_id)
    assert (failed.status, failed.attempts) == (JobStatus.FAILED, 3)
    assert failed.last_error == "RuntimeError: boom"


async def test_long_error_message_is_truncated(handler: Any) -> None:
    async def verbose(_session: AsyncSession, _payload: dict[str, Any]) -> None:
        raise RuntimeError("x" * 5000)

    handler(verbose)
    job_id = await add_job()
    await runner().run_once()
    assert len((await job(job_id)).last_error or "") == 2000


async def test_permanent_error_fails_immediately(handler: Any) -> None:
    async def permanent(_session: AsyncSession, _payload: dict[str, Any]) -> None:
        raise PermanentJobError("upload does not exist")

    handler(permanent)
    job_id = await add_job()
    await runner().run_once()
    failed = await job(job_id)
    assert (failed.status, failed.attempts) == (JobStatus.FAILED, 1)
    assert failed.last_error == "PermanentJobError: upload does not exist"


async def test_unknown_kind_fails_with_message() -> None:
    assert registry.get(JobKind.BUILD_EXPORT) is None
    job_id = await add_job(JobKind.BUILD_EXPORT)
    await runner().run_once()
    failed = await job(job_id)
    assert failed.status == JobStatus.FAILED
    assert failed.last_error == "no handler for BUILD_EXPORT"


async def test_handler_changes_roll_back_on_error(handler: Any) -> None:
    async def write_then_fail(session: AsyncSession, _payload: dict[str, Any]) -> None:
        session.add(RateLimitCounter(bucket="handler-side-effect", window_start=utcnow(), count=1))
        await session.flush()
        raise RuntimeError("after writing")

    handler(write_then_fail)
    job_id = await add_job()
    await runner().run_once()
    async with get_sessionmaker()() as session:
        rows = await session.scalar(
            select(func.count())
            .select_from(RateLimitCounter)
            .where(RateLimitCounter.bucket == "handler-side-effect")
        )
    assert rows == 0
    assert (await job(job_id)).status == JobStatus.PENDING


async def test_stale_running_job_is_recovered(handler: Any) -> None:
    handler(noop)
    stale = await add_job(payload={"n": 1})
    fresh = await add_job(payload={"n": 2})
    await set_job(
        stale, status=JobStatus.RUNNING, locked_at=utcnow() - timedelta(seconds=700), attempts=1
    )
    await set_job(
        fresh, status=JobStatus.RUNNING, locked_at=utcnow() - timedelta(seconds=10), attempts=1
    )

    assert await runner(stale_seconds=600).run_once() is True
    recovered = await job(stale)
    assert (recovered.status, recovered.attempts) == (JobStatus.DONE, 2)
    assert (await job(fresh)).status == JobStatus.RUNNING  # still within its lease


async def test_job_log_line_has_fields_but_no_payload(
    handler: Any, caplog: pytest.LogCaptureFixture
) -> None:
    handler(noop)
    caplog.set_level(logging.INFO, logger="tallytrail.worker")
    job_id = await add_job(payload={"upload_id": "payload-value-must-not-be-logged"})
    await runner().run_once()
    (record,) = [r for r in caplog.records if r.getMessage() == "job"]
    assert record.__dict__["job_id"] == job_id
    assert record.__dict__["kind"] == TEST_KIND.value
    assert record.__dict__["attempt"] == 1
    assert record.__dict__["outcome"] == "done"
    assert "duration_ms" in record.__dict__
    assert "payload-value-must-not-be-logged" not in caplog.text


# ---- concurrency (real commits) --------------------------------------------------------------


@pytest.fixture
async def stop_runners() -> AsyncIterator[list[asyncio.Task[None]]]:
    tasks: list[asyncio.Task[None]] = []
    yield tasks
    for task in tasks:
        task.cancel()


async def wait_until(predicate: Any) -> None:
    """Poll `predicate` until true; callers bound the wait with asyncio.timeout."""
    # Polls the database, which has no event to wait on.
    while not await predicate():  # noqa: ASYNC110
        await asyncio.sleep(0.05)


@pytest.mark.committing
async def test_two_workers_never_claim_same_job(
    handler: Any, stop_runners: list[asyncio.Task[None]]
) -> None:
    runs: Counter[int] = Counter()

    async def record(_session: AsyncSession, payload: dict[str, Any]) -> None:
        runs[payload["n"]] += 1
        await asyncio.sleep(0.01)

    handler(record)
    async with get_sessionmaker()() as session, session.begin():
        for n in range(50):
            await enqueue(session, TEST_KIND, {"n": n})

    workers = [runner(concurrency=3), runner(concurrency=3)]
    stop_runners.extend(asyncio.create_task(w.run()) for w in workers)

    async def all_done() -> bool:
        return await count_jobs(JobStatus.DONE) == 50

    async with asyncio.timeout(30):
        await wait_until(all_done)
    for w in workers:
        w.stop()
    await asyncio.wait_for(asyncio.gather(*stop_runners), timeout=10)

    assert sorted(runs) == list(range(50))
    assert set(runs.values()) == {1}, "a job ran more than once"
    async with get_sessionmaker()() as session:
        attempts = (await session.execute(select(Job.attempts))).scalars().all()
    assert set(attempts) == {1}


@pytest.mark.committing
async def test_scheduler_runs_on_one_worker_only() -> None:
    ticks: list[str] = []

    def make_scheduler(name: str) -> Scheduler:
        scheduler = Scheduler()

        @scheduler.every(30, name="TEST", lock_key=7243999)
        async def task(session: AsyncSession) -> None:
            ticks.append(name)
            await enqueue(
                session, JobKind.REVEAL_DUE, {}
            )  # no dedupe: only the lock prevents doubles
            await asyncio.sleep(0.3)  # hold the transaction (and its lock) while the other tries

        return scheduler

    first, second = make_scheduler("a"), make_scheduler("b")
    results = await asyncio.gather(
        first.tick(first.tasks[0], get_sessionmaker()),
        second.tick(second.tasks[0], get_sessionmaker()),
    )
    assert sorted(results) == [False, True]
    assert len(ticks) == 1
    assert await count_jobs() == 1


def test_default_scheduler_tasks() -> None:
    tasks = {t.name: t.seconds for t in default_scheduler().tasks}
    assert tasks == {"REVEAL_DUE": 30, "MERKLE_BATCH": 900}


@pytest.fixture
def periodic_handlers() -> Iterator[None]:
    """Register no-op handlers for the periodic kinds for one test."""
    kinds = (JobKind.REVEAL_DUE, JobKind.MERKLE_BATCH)
    previous = {kind: registry.get(kind) for kind in kinds}
    for kind in kinds:
        registry.unregister(kind)
        registry.register(kind)(noop)
    yield
    for kind in kinds:
        registry.unregister(kind)
        if previous[kind] is not None:
            registry.register(kind)(previous[kind])  # type: ignore[arg-type]


@pytest.mark.committing
async def test_default_scheduler_enqueues_deduplicated_jobs(periodic_handlers: None) -> None:
    scheduler = default_scheduler()
    for _ in range(2):
        for task in scheduler.tasks:
            assert await scheduler.tick(task, get_sessionmaker()) is True
    async with get_sessionmaker()() as session:
        kinds = (await session.execute(select(Job.kind))).scalars().all()
    assert sorted(kinds) == ["MERKLE_BATCH", "REVEAL_DUE"]


@pytest.fixture
def no_periodic_handlers() -> Iterator[None]:
    """Remove the periodic kinds' handlers (BE-14 registers REVEAL_DUE) for one test."""
    kinds = (JobKind.REVEAL_DUE, JobKind.MERKLE_BATCH)
    previous = {kind: registry.get(kind) for kind in kinds}
    for kind in kinds:
        registry.unregister(kind)
    yield
    for kind in kinds:
        registry.unregister(kind)
        if previous[kind] is not None:
            registry.register(kind)(previous[kind])  # type: ignore[arg-type]


async def test_scheduler_skips_periodic_jobs_without_a_handler(
    no_periodic_handlers: None,
) -> None:
    assert registry.get(JobKind.REVEAL_DUE) is None
    assert registry.get(JobKind.MERKLE_BATCH) is None
    scheduler = default_scheduler()
    for task in scheduler.tasks:
        assert await scheduler.tick(task, get_sessionmaker()) is True  # ticked, nothing to do
    assert await count_jobs() == 0


async def test_scheduler_enqueues_once_a_handler_is_registered(
    no_periodic_handlers: None,
) -> None:
    registry.register(JobKind.REVEAL_DUE)(noop)
    scheduler = default_scheduler()
    reveal = next(t for t in scheduler.tasks if t.name == "REVEAL_DUE")
    merkle = next(t for t in scheduler.tasks if t.name == "MERKLE_BATCH")
    await scheduler.tick(reveal, get_sessionmaker())
    await scheduler.tick(merkle, get_sessionmaker())
    async with get_sessionmaker()() as session:
        kinds = (await session.execute(select(Job.kind))).scalars().all()
    assert kinds == ["REVEAL_DUE"]  # MERKLE_BATCH still has no handler


@pytest.mark.committing
async def test_health_reports_queue_depth(client: AsyncClient) -> None:
    pending = await add_job(payload={"n": 1})
    running = await add_job(payload={"n": 2})
    done = await add_job(payload={"n": 3})
    await set_job(running, status=JobStatus.RUNNING, locked_at=utcnow())
    await set_job(done, status=JobStatus.DONE)
    assert pending
    body = (await client.get("/api/v1/health")).json()
    assert body["queue_depth"] == 2


@pytest.mark.committing
async def test_graceful_shutdown_lets_running_job_finish(
    handler: Any, stop_runners: list[asyncio.Task[None]]
) -> None:
    started = asyncio.Event()
    finished: list[int] = []

    async def slow(_session: AsyncSession, payload: dict[str, Any]) -> None:
        started.set()
        await asyncio.sleep(0.5)
        finished.append(payload["n"])

    handler(slow)
    job_id = await add_job(payload={"n": 1})
    worker = runner(concurrency=2)
    task = asyncio.create_task(worker.run())
    stop_runners.append(task)
    await asyncio.wait_for(started.wait(), timeout=10)

    worker.stop()
    later = await add_job(payload={"n": 2})  # enqueued after stop: must not be claimed
    await asyncio.wait_for(task, timeout=10)  # returns cleanly
    assert task.exception() is None
    assert finished == [1]
    assert (await job(job_id)).status == JobStatus.DONE
    assert (await job(later)).status == JobStatus.PENDING
