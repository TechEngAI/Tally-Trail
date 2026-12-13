"""Shared schema types."""

from datetime import datetime
from typing import Annotated

from pydantic import PlainSerializer

from app.core.time import to_iso

# Timestamps are serialised as YYYY-MM-DDTHH:MM:SS.ffffffZ (contract §1.1).
UtcDatetime = Annotated[datetime, PlainSerializer(to_iso, return_type=str)]
