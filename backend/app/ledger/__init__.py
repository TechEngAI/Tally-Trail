"""Tamper-evident ledger: append, verify, Merkle trees.

Features record actions with `ledger.append(session, event_type, actor, payload)`.
"""

from app.ledger.events import EventType
from app.ledger.service import append

__all__ = ["EventType", "append"]
