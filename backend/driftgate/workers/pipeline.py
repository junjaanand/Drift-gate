import asyncio
import os
import socket

import httpx
import structlog

from driftgate.adapters.pg.db import AsyncSessionLocal
from driftgate.config import settings
from driftgate.services.pipeline import claim_event_batch, process_single_event

log = structlog.get_logger()


async def run_pipeline_worker() -> None:
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    log.info("pipeline_worker_started", worker_id=worker_id)

    async with httpx.AsyncClient(timeout=5.0) as client:
        while True:
            try:
                async with AsyncSessionLocal() as db:
                    batch = await claim_event_batch(
                        db, worker_id=worker_id, limit=settings.pipeline_batch_size
                    )
                if not batch:
                    await asyncio.sleep(0.25)
                    continue

                for evt in batch:
                    async with AsyncSessionLocal() as db:
                        await process_single_event(db, evt.id, client)
            except Exception as exc:
                log.exception("pipeline_worker_loop_error", error=str(exc))
                await asyncio.sleep(1.0)


if __name__ == "__main__":
    asyncio.run(run_pipeline_worker())
