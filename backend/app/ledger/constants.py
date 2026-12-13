"""Ledger constants."""

# pg_advisory_xact_lock key that serialises every ledger append system-wide.
LEDGER_APPEND_LOCK_KEY = 7243911

# prev_hash of the first ledger entry.
ZERO_HASH = "0" * 64
