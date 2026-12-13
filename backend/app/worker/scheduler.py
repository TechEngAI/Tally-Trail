"""Periodic tasks run inside the worker process.

Each tick runs in its own transaction after `pg_try_advisory_xact_lock(<key>)`: if another
worker holds the lock the tick is skipped, so one instance runs at a time across processes.
The default tasks only enqueue deduplicated jobs; their handlers arrive in later tasks
(REVEAL_DUE in BE-14, MERKLE_BATCH in BE-17). Until then those jobs end FAILED with
"no handler for <kind>", which is expected.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.worker.kinds import JobKind
from app.worker.queue import enqueue

logger = logging.getLogger("tallytrail.scheduler")

TaskFn = Callable[[AsyncSession], Awaitable[None]]

REVEAL_DUE_LOCK = 7243921
MERKLE_BATCH_LOCK = 7243922


@dataclass
class PeriodicTask:
    name: str
    seconds: float
    lock_key: int
    fn: TaskFn
    next_run: float = 0.0


@dataclass
class Scheduler:
    tasks: list[PeriodicTask] = field(default_factory=list)

    def every(self, seconds: float, *, name: str, lock_key: int) -> Callable[[TaskFn], TaskFn]:
        """Register `fn` to run every `seconds` (first run on the first loop)."""

        def decorator(fn: TaskFn) -> TaskFn:
            self.tasks.append(PeriodicTask(name, seconds, lock_key, fn))
            return fn

        return decorator

    async def tick(
        self, task: PeriodicTask, session_factory: async_sessionmaker[AsyncSession]
    ) -> bool:
        """Run `task` once if no other worker is running it. Returns whether it ran."""
        async with session_factory() as session, session.begin():
            acquired = await session.scalar(select(func.pg_try_advisory_xact_lock(task.lock_key)))
            if not acquired:
                return False
            await task.fn(session)
            return True

    async def run(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        stop: asyncio.Event,
        poll_seconds: float,
    ) -> None:
        """Tick due tasks until `stop` is set. A failing tick is logged and retried next time."""
        loop = asyncio.get_running_loop()
        while not stop.is_set():
            now = loop.time()
            for task in self.tasks:
                if now >= task.next_run:
                    task.next_run = now + task.seconds
                    try:
                        await self.tick(task, session_factory)
                    except Exception:
                        logger.exception("scheduled task failed", extra={"kind": task.name})
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=poll_seconds)


def default_scheduler() -> Scheduler:
    """REVEAL_DUE every 30 s and MERKLE_BATCH every 15 min, both deduplicated."""
    scheduler = Scheduler()

    @scheduler.every(30, name="REVEAL_DUE", lock_key=REVEAL_DUE_LOCK)
    async def reveal_due(session: AsyncSession) -> None:
        await enqueue(session, JobKind.REVEAL_DUE, {}, dedupe=True)

    @scheduler.every(900, name="MERKLE_BATCH", lock_key=MERKLE_BATCH_LOCK)
    async def merkle_batch(session: AsyncSession) -> None:
        await enqueue(session, JobKind.MERKLE_BATCH, {}, dedupe=True)

    return scheduler
