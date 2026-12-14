"""Job handlers by kind.

    @register(JobKind.EXTRACT)
    async def extract(session: AsyncSession, payload: dict) -> None: ...

The runner opens one transaction per job and passes its session; if the handler raises, every
change it made rolls back and the retry bookkeeping happens in a separate transaction.

**Handlers must be idempotent:** after a crash a job can run again (stale RUNNING jobs are put
back to PENDING), so running the same payload twice must leave the same result. Handlers write
their own ledger entries for the decisions they make.

A handler may also give `on_final_failure`: it runs once, in its own transaction, when the job
ends FAILED (third failed attempt or a PermanentJobError), with the payload and the exception
class name. Use it to record the failure (e.g. mark the upload FAILED); it must be idempotent too.

Feature tasks register their handlers by importing their module from `load_handlers()`.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.worker.kinds import JobKind

# Payloads are small JSON objects; each handler reads its own keys.
Handler = Callable[[AsyncSession, dict[str, Any]], Awaitable[None]]
# (session, payload, exception class name) -> None
FailureHook = Callable[[AsyncSession, dict[str, Any], str], Awaitable[None]]

_handlers: dict[str, Handler] = {}
_failure_hooks: dict[str, FailureHook] = {}


def register(
    kind: JobKind | str, *, on_final_failure: FailureHook | None = None
) -> Callable[[Handler], Handler]:
    """Decorator registering `fn` as the handler for `kind` (one handler per kind)."""

    def decorator(fn: Handler) -> Handler:
        key = str(kind)
        if key in _handlers and _handlers[key] is not fn:
            raise ValueError(f"a handler for {key} is already registered")
        _handlers[key] = fn
        if on_final_failure is not None:
            _failure_hooks[key] = on_final_failure
        return fn

    return decorator


def unregister(kind: JobKind | str) -> None:
    """Remove a handler and its failure hook (used by tests)."""
    _handlers.pop(str(kind), None)
    _failure_hooks.pop(str(kind), None)


def get(kind: str) -> Handler | None:
    return _handlers.get(kind)


def get_failure_hook(kind: str) -> FailureHook | None:
    return _failure_hooks.get(kind)


def load_handlers() -> None:
    """Import the modules that register handlers. Feature tasks add their imports here."""
    from app.worker.handlers import (
        compare_unit,  # noqa: F401  (BE-15: COMPARE_UNIT)
        extract,  # noqa: F401  (BE-12: EXTRACT)
        reveal_due,  # noqa: F401  (BE-14: REVEAL_DUE)
        run_checks,  # noqa: F401  (BE-13: RUN_CHECKS)
    )
