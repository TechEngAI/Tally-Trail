"""Job handlers by kind.

    @register(JobKind.EXTRACT)
    async def extract(session: AsyncSession, payload: dict) -> None: ...

The runner opens one transaction per job and passes its session; if the handler raises, every
change it made rolls back and the retry bookkeeping happens in a separate transaction.

**Handlers must be idempotent:** after a crash a job can run again (stale RUNNING jobs are put
back to PENDING), so running the same payload twice must leave the same result. Handlers write
their own ledger entries for the decisions they make.

Feature tasks register their handlers by importing their module from `load_handlers()`.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.worker.kinds import JobKind

# Payloads are small JSON objects; each handler reads its own keys.
Handler = Callable[[AsyncSession, dict[str, Any]], Awaitable[None]]

_handlers: dict[str, Handler] = {}


def register(kind: JobKind | str) -> Callable[[Handler], Handler]:
    """Decorator registering `fn` as the handler for `kind` (one handler per kind)."""

    def decorator(fn: Handler) -> Handler:
        key = str(kind)
        if key in _handlers and _handlers[key] is not fn:
            raise ValueError(f"a handler for {key} is already registered")
        _handlers[key] = fn
        return fn

    return decorator


def unregister(kind: JobKind | str) -> None:
    """Remove a handler (used by tests)."""
    _handlers.pop(str(kind), None)


def get(kind: str) -> Handler | None:
    return _handlers.get(kind)


def load_handlers() -> None:
    """Import the modules that register handlers. Feature tasks add their imports here."""
    return None
