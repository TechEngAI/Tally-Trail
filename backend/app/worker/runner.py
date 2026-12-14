"""Background worker (`python -m app.worker.runner`).

WORKER_CONCURRENCY asyncio tasks each loop: recover stale jobs, claim one, run its handler in
one transaction, record the outcome. They sleep WORKER_POLL_SECONDS when nothing is ready.
The scheduler's periodic tasks run in the same process. SIGTERM/SIGINT stop claiming, let
running jobs finish (up to 30 s) and exit 0. One JSON log line per job (never the payload).
"""

import asyncio
import logging
import signal
import time
from contextlib import suppress

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_engine, get_sessionmaker
from app.worker import registry
from app.worker.queue import (
    ClaimedJob,
    PermanentJobError,
    claim,
    finish_failure,
    finish_success,
    recover_stale,
)
from app.worker.scheduler import Scheduler, default_scheduler

SHUTDOWN_GRACE_SECONDS = 30.0

logger = logging.getLogger("tallytrail.worker")


class Runner:
    """Claims and runs jobs until stopped."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        concurrency: int = 4,
        poll_seconds: float = 1.0,
        stale_seconds: int = 600,
        scheduler: Scheduler | None = None,
        shutdown_grace_seconds: float = SHUTDOWN_GRACE_SECONDS,
    ) -> None:
        self.session_factory = session_factory
        self.concurrency = concurrency
        self.poll_seconds = poll_seconds
        self.stale_seconds = stale_seconds
        self.scheduler = scheduler
        self.shutdown_grace_seconds = shutdown_grace_seconds
        self._stop = asyncio.Event()

    def stop(self) -> None:
        """Stop claiming new jobs; running jobs are allowed to finish."""
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    async def run_once(self) -> bool:
        """Recover stale jobs, then claim and run one job. Returns whether a job ran."""
        await recover_stale(self.session_factory, self.stale_seconds)
        job = await claim(self.session_factory)
        if job is None:
            return False
        await self._execute(job)
        return True

    async def _execute(self, job: ClaimedJob) -> None:
        started = time.perf_counter()
        handler = registry.get(job.kind)
        if handler is None:
            outcome = await finish_failure(
                self.session_factory, job, f"no handler for {job.kind}", permanent=True
            )
        else:
            try:
                async with self.session_factory() as session, session.begin():
                    await handler(session, dict(job.payload))
            except Exception as exc:  # any handler failure is recorded, never crashes the worker
                outcome = await finish_failure(
                    self.session_factory, job, exc, permanent=isinstance(exc, PermanentJobError)
                )
                if outcome == "failed":
                    await self._on_final_failure(job, exc)
            else:
                await finish_success(self.session_factory, job.id)
                outcome = "done"
        logger.info(
            "job",
            extra={
                "job_id": job.id,
                "kind": job.kind,
                "attempt": job.attempts,
                "outcome": outcome,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )

    async def _on_final_failure(self, job: ClaimedJob, error: BaseException) -> None:
        """Run the kind's failure hook in its own transaction; a hook error is logged only."""
        hook = registry.get_failure_hook(job.kind)
        if hook is None:
            return
        try:
            async with self.session_factory() as session, session.begin():
                await hook(session, dict(job.payload), type(error).__name__)
        except Exception:
            logger.exception("final-failure hook error", extra={"job_id": job.id})

    async def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                ran = await self.run_once()
            except Exception:  # database hiccup: log and keep polling
                logger.exception("worker loop error")
                ran = False
            if not ran:
                with suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), timeout=self.poll_seconds)

    async def run(self) -> None:
        """Run the worker loops (and the scheduler) until stop(); then drain and return."""
        workers = [asyncio.create_task(self._worker_loop()) for _ in range(self.concurrency)]
        tasks = list(workers)
        if self.scheduler is not None:
            tasks.append(
                asyncio.create_task(
                    self.scheduler.run(self.session_factory, self._stop, self.poll_seconds)
                )
            )
        logger.info("worker started", extra={"outcome": f"concurrency={self.concurrency}"})
        await self._stop.wait()
        _, pending = await asyncio.wait(tasks, timeout=self.shutdown_grace_seconds)
        for task in pending:  # jobs still running after the grace period
            task.cancel()
        if pending:
            await asyncio.wait(pending)
        logger.info("worker stopped")


async def main_async() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    registry.load_handlers()
    runner = Runner(
        get_sessionmaker(),
        concurrency=settings.worker_concurrency,
        poll_seconds=settings.worker_poll_seconds,
        stale_seconds=settings.worker_stale_seconds,
        scheduler=default_scheduler(),
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with suppress(NotImplementedError):  # not available on Windows event loops
            loop.add_signal_handler(sig, runner.stop)
    try:
        await runner.run()
    finally:
        await get_engine().dispose()
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(main_async()))


if __name__ == "__main__":
    main()
