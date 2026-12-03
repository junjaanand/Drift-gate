import asyncio

import structlog

from driftgate.adapters.pg.db import AsyncSessionLocal
from driftgate.services.pipeline import reap_expired_leases

log = structlog.get_logger()


async def run_reaper() -> None:
    log.info("reaper_worker_started")
    while True:
        try:
            async with AsyncSessionLocal() as db:
                reaped = await reap_expired_leases(db)
            if reaped:
                log.warning("reaped_expired_leases", count=reaped)
        except Exception as exc:
            log.exception("reaper_error", error=str(exc))
        await asyncio.sleep(10.0)


if __name__ == "__main__":
    asyncio.run(run_reaper())
