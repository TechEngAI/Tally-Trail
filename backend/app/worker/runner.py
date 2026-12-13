"""Background worker entry point (`python -m app.worker.runner`).

For now it only logs that it is idle every 30 seconds; later tasks add the job runner.
"""

import asyncio
import logging

IDLE_INTERVAL_SECONDS = 30

logger = logging.getLogger("tallytrail.worker")


async def run_forever(interval: float = IDLE_INTERVAL_SECONDS) -> None:
    """Log "worker idle" every `interval` seconds until cancelled."""
    while True:
        logger.info("worker idle")
        await asyncio.sleep(interval)


def main() -> None:
    """Configure logging and run the idle loop."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        asyncio.run(run_forever())
    except KeyboardInterrupt:
        logger.info("worker stopped")


if __name__ == "__main__":
    main()
