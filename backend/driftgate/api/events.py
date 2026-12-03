from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.adapters.pg.models import Event, EventLog
from driftgate.domain.ids import uuid7

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("")
async def list_events(
    db: Annotated[AsyncSession, Depends(get_db)],
    workspace_id: Annotated[str, Query()],
    status: Annotated[str | None, Query()] = None,
    cursor_at: Annotated[datetime | None, Query()] = None,
    cursor_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    try:
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    stmt = select(Event).where(Event.workspace_id == ws_uuid)
    if status:
        stmt = stmt.where(Event.status == status)

    if cursor_at is not None and cursor_id is not None:
        c_uuid = UUID(cursor_id)
        stmt = stmt.where(
            or_(
                Event.received_at < cursor_at,
                (Event.received_at == cursor_at) & (Event.id < c_uuid),
            )
        )

    stmt = stmt.order_by(desc(Event.received_at), desc(Event.id)).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()

    items = [
        {
            "id": str(e.id),
            "external_id": e.external_id,
            "event_type": e.event_type,
            "status": e.status,
            "attempts": e.attempts,
            "ordering_key": e.ordering_key,
            "adapter_version_id": str(e.adapter_version_id) if e.adapter_version_id else None,
            "error": e.error,
            "received_at": e.received_at.isoformat() if e.received_at else None,
            "delivered_at": e.delivered_at.isoformat() if e.delivered_at else None,
        }
        for e in rows
    ]

    next_cursor = None
    if len(rows) == limit:
        last = rows[-1]
        next_cursor = {"cursor_at": last.received_at.isoformat(), "cursor_id": str(last.id)}

    return {"items": items, "next_cursor": next_cursor}


@router.get("/{event_id}")
async def get_event_detail(
    event_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    workspace_id: str = Query(...),
) -> dict:
    try:
        e_uuid = UUID(event_id)
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid UUID") from exc

    ev = (
        await db.execute(select(Event).where(Event.id == e_uuid, Event.workspace_id == ws_uuid))
    ).scalar_one_or_none()
    if ev is None:
        raise HTTPException(status_code=404, detail="Event not found")

    logs = (
        (
            await db.execute(
                select(EventLog).where(EventLog.event_id == e_uuid).order_by(EventLog.at.asc())
            )
        )
        .scalars()
        .all()
    )

    return {
        "id": str(ev.id),
        "external_id": ev.external_id,
        "event_type": ev.event_type,
        "status": ev.status,
        "attempts": ev.attempts,
        "ordering_key": ev.ordering_key,
        "raw_body": ev.raw_body.decode("utf-8", errors="replace"),
        "parsed": ev.parsed,
        "canonical": ev.canonical,
        "error": ev.error,
        "received_at": ev.received_at.isoformat() if ev.received_at else None,
        "delivered_at": ev.delivered_at.isoformat() if ev.delivered_at else None,
        "timeline": [
            {"at": lg.at.isoformat(), "kind": lg.kind, "detail": lg.detail} for lg in logs
        ],
    }


@router.post("/{event_id}/replay")
async def replay_single_event(
    event_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    workspace_id: str = Query(...),
) -> dict:
    try:
        e_uuid = UUID(event_id)
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid UUID") from exc

    ev = (
        await db.execute(select(Event).where(Event.id == e_uuid, Event.workspace_id == ws_uuid))
    ).scalar_one_or_none()
    if ev is None:
        raise HTTPException(status_code=404, detail="Event not found")

    ev.status = "received"
    ev.locked_by = None
    ev.locked_until = None
    await db.execute(
        text("UPDATE events SET next_attempt_at = now() WHERE id = :id"), {"id": e_uuid}
    )
    db.add(EventLog(id=uuid7(), event_id=ev.id, kind="manual_replay", detail={}))
    await db.commit()
    return {"status": "requeued", "event_id": event_id}
