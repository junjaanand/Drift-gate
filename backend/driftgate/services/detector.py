import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.models import Event, HealCase, HealStep, Workspace
from driftgate.config import settings
from driftgate.domain.ids import uuid7


async def sentinel_evaluate_and_open(db: AsyncSession, event: Event) -> UUID | None:
    """Cluster quarantined events and open single-flight heal case when trigger threshold holds."""
    if not event.event_type:
        return None

    ws = (
        await db.execute(select(Workspace).where(Workspace.id == event.workspace_id))
    ).scalar_one()

    # Check per-workspace hourly heal-case budget
    recent_cases = (
        await db.execute(
            text(
                """
                SELECT count(*) FROM heal_cases
                WHERE workspace_id = :ws
                  AND opened_at >= now() - interval '1 hour'
                """
            ),
            {"ws": ws.id},
        )
    ).scalar_one()
    if recent_cases >= ws.heal_cases_per_hour:
        return None

    # Attach to existing open heal case for (workspace, source, event_type) if any
    existing_case = (
        await db.execute(
            select(HealCase).where(
                HealCase.workspace_id == event.workspace_id,
                HealCase.source_id == event.source_id,
                HealCase.event_type == event.event_type,
                HealCase.state.notin_(["resolved", "closed"]),
            )
        )
    ).scalar_one_or_none()
    if existing_case is not None:
        event.heal_case_id = existing_case.id
        return existing_case.id

    # Count unassigned quarantined events in lookback window
    min_needed = 1 if settings.demo_mode else settings.sentinel_min_events
    q_ids = (
        (
            await db.execute(
                text(
                    """
                    SELECT id FROM events
                    WHERE workspace_id = :ws
                      AND source_id = :sid
                      AND event_type = :etype
                      AND status = 'quarantined'
                      AND heal_case_id IS NULL
                      AND received_at >= now() - make_interval(secs => :win)
                    """
                ),
                {
                    "ws": event.workspace_id,
                    "sid": event.source_id,
                    "etype": event.event_type,
                    "win": settings.sentinel_window_seconds,
                },
            )
        )
        .scalars()
        .all()
    )

    if len(q_ids) < min_needed:
        return None

    case_id = uuid7()
    debounce_until = datetime.now(UTC) + timedelta(milliseconds=settings.sentinel_debounce_ms)

    insert_stmt = (
        pg_insert(HealCase)
        .values(
            id=case_id,
            workspace_id=event.workspace_id,
            source_id=event.source_id,
            event_type=event.event_type,
            state="OPENED",
            version=1,
            debounce_until=debounce_until,
        )
        .on_conflict_do_nothing(
            index_elements=["workspace_id", "source_id", "event_type"],
            index_where=text("state NOT IN ('resolved', 'closed')"),
        )
        .returning(HealCase.id)
    )
    created_id = (await db.execute(insert_stmt)).scalar_one_or_none()

    if created_id is None:
        existing_id = (
            await db.execute(
                select(HealCase.id).where(
                    HealCase.workspace_id == event.workspace_id,
                    HealCase.source_id == event.source_id,
                    HealCase.event_type == event.event_type,
                    HealCase.state.notin_(["resolved", "closed"]),
                )
            )
        ).scalar_one()
        event.heal_case_id = existing_id
        return existing_id

    # Attach all clustered quarantined events in window
    await db.execute(
        text(
            """
            UPDATE events
            SET heal_case_id = :cid
            WHERE workspace_id = :ws
              AND source_id = :sid
              AND event_type = :etype
              AND status = 'quarantined'
              AND heal_case_id IS NULL
            """
        ),
        {
            "cid": created_id,
            "ws": event.workspace_id,
            "sid": event.source_id,
            "etype": event.event_type,
        },
    )
    event.heal_case_id = created_id

    db.add(
        HealStep(
            id=uuid7(),
            heal_case_id=created_id,
            seq=1,
            node="OPENED",
            status="completed",
            summary=f"Sentinel opened single-flight heal case ({len(q_ids)} quarantined)",
            output={"quarantined_count": len(q_ids)},
            finished_at=datetime.now(UTC),
        )
    )
    await db.execute(
        text("SELECT pg_notify('dg_events', :p)"),
        {
            "p": json.dumps(
                {
                    "type": "heal.state",
                    "workspace_id": str(event.workspace_id),
                    "heal_case_id": str(created_id),
                    "state": "OPENED",
                }
            )
        },
    )
    return created_id
