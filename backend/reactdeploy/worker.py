from __future__ import annotations

import logging
import signal
import time

from .builds import claim_next_job, process_job
from .config import get_settings
from .database import SessionLocal, create_database

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("reactdeploy.worker")
running = True


def stop_worker(*_: object) -> None:
    global running
    running = False


def main() -> None:
    global running
    settings = get_settings()
    create_database()
    signal.signal(signal.SIGTERM, stop_worker)
    signal.signal(signal.SIGINT, stop_worker)
    logger.info("ReactDeploy worker started")
    while running:
        with SessionLocal() as db:
            job = claim_next_job(db)
        if job:
            logger.info("Processing build job %s", job.id)
            process_job(job.id, settings)
        else:
            time.sleep(settings.worker_poll_seconds)
    logger.info("ReactDeploy worker stopped")


if __name__ == "__main__":
    main()
