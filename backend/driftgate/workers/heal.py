import asyncio

import structlog
from sqlalchemy import select

from driftgate.adapters.pg.db import AsyncSessionLocal
from driftgate.adapters.pg.models import HealCase
from driftgate.services.heal_engine import advance_heal_case

log = structlog.get_logger()


async def run_heal_worker() -> None:
    log.info("heal_worker_started")
    while True:
        try:
            async with AsyncSessionLocal() as db:
                open_ids = (
                    (
                        await db.execute(
                            select(HealCase.id).where(
                                HealCase.state.in_(
                                    ["OPENED", "ANALYZING", "PROPOSING", "VERIFYING"]
                                )
                            )
                        )
                    )
                    .scalars()
                    .all()
                )

            if not open_ids:
                await asyncio.sleep(0.5)
                continue

            for cid in open_ids:
                async with AsyncSessionLocal() as db:
                    await advance_heal_case(db, cid)
            await asyncio.sleep(0.25)
        except Exception as exc:
            log.exception("heal_worker_error", error=str(exc))
            await asyncio.sleep(1.0)


if __name__ == "__main__":
    asyncio.run(run_heal_worker())
