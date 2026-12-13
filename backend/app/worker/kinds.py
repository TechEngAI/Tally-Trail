"""Job kinds handled by the worker."""

from enum import StrEnum


class JobKind(StrEnum):
    EXTRACT = "EXTRACT"
    RUN_CHECKS = "RUN_CHECKS"
    COMPARE_UNIT = "COMPARE_UNIT"
    REVEAL_DUE = "REVEAL_DUE"
    MERKLE_BATCH = "MERKLE_BATCH"
    BUILD_EXPORT = "BUILD_EXPORT"
    INGEST_IREV = "INGEST_IREV"
