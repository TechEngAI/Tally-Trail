"""ledger_entries (append-only hash chain), merkle_roots, merkle_anchors."""

from datetime import datetime

from sqlalchemy import CHAR, BigInteger, CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import NOW, TZ, JsonDict, created_at


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (Index("ledger_entries_pu_idx", text("(payload->>'pu_id')")),)

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[JsonDict] = mapped_column(JSONB, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    prev_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False, unique=True)
    key_id: Mapped[str] = mapped_column(Text, nullable=False)
    server_sig: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at()


class MerkleRoot(Base):
    __tablename__ = "merkle_roots"
    __table_args__ = (CheckConstraint("from_seq <= to_seq", name="seq_order"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    from_seq: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ledger_entries.seq"), nullable=False
    )
    to_seq: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ledger_entries.seq"), nullable=False
    )
    root: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    key_id: Mapped[str] = mapped_column(Text, nullable=False)
    server_sig: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)


class MerkleAnchor(Base):
    __tablename__ = "merkle_anchors"

    merkle_root_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("merkle_roots.id"), primary_key=True, autoincrement=False
    )
    anchor_url: Mapped[str] = mapped_column(Text, nullable=False)
    anchored_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
