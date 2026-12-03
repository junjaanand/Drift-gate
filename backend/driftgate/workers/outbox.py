import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import select, text

from driftgate.adapters.github import GitHubPRClient
from driftgate.adapters.pg.db import AsyncSessionLocal
from driftgate.adapters.pg.models import AdapterVersion, Outbox
from driftgate.config import settings
from driftgate.domain.retry import compute_backoff_seconds

log = structlog.get_logger()


async def process_outbox_once() -> int:
    client = GitHubPRClient(token=settings.github_token, repo=settings.github_repo)
    processed = 0

    async with AsyncSessionLocal() as db:
        rows = (
            (
                await db.execute(
                    select(Outbox)
                    .where(Outbox.status == "pending", Outbox.next_attempt_at <= datetime.now(UTC))
                    .limit(10)
                )
            )
            .scalars()
            .all()
        )
        for item in rows:
            processed += 1
            if item.kind == "github_pr":
                if not client.is_configured():
                    item.status = "skipped"
                    item.last_error = "GITHUB_TOKEN/GITHUB_REPO not set (.diff still available)"
                    continue
                try:
                    p = item.payload
                    pr_url = await client.open_heal_pr(
                        branch=p["branch"],
                        title=p["title"],
                        body=p["body"],
                        files=p["files"],
                    )
                    item.status = "sent"
                    item.last_error = None
                    av_id = UUID(p["adapter_version_id"])
                    av = (
                        await db.execute(select(AdapterVersion).where(AdapterVersion.id == av_id))
                    ).scalar_one_or_none()
                    if av is not None:
                        av.pr_url = pr_url
                    await db.execute(
                        text("SELECT pg_notify('dg_events', :msg)"),
                        {
                            "msg": json.dumps(
                                {
                                    "type": "heal.pr",
                                    "workspace_id": str(item.workspace_id),
                                    "pr_url": pr_url,
                                }
                            )
                        },
                    )
                except Exception as exc:
                    item.attempts += 1
                    item.last_error = str(exc)[:400]
                    if item.attempts >= 6:
                        item.status = "failed"
                    else:
                        delay = compute_backoff_seconds(item.attempts)
                        item.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)
        await db.commit()
    return processed


async def run_outbox_worker() -> None:
    log.info("outbox_worker_started")
    while True:
        try:
            cnt = await process_outbox_once()
            await asyncio.sleep(0.5 if cnt > 0 else 2.0)
        except Exception as exc:
            log.exception("outbox_worker_error", error=str(exc))
            await asyncio.sleep(2.0)


if __name__ == "__main__":
    asyncio.run(run_outbox_worker())
