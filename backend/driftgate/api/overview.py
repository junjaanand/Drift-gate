from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db

router = APIRouter(prefix="/api", tags=["overview"])


@router.get("/overview")
async def get_overview(
    db: Annotated[AsyncSession, Depends(get_db)],
    workspace_id: str = Query(...),
) -> dict:
    try:
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    counts_sql = text(
        """
        SELECT
            count(*) AS total_events,
            count(*) FILTER (WHERE status = 'delivered') AS delivered,
            count(*) FILTER (WHERE status = 'quarantined') AS quarantined,
            count(*) FILTER (WHERE status = 'held') AS held,
            count(*) FILTER (WHERE status = 'processing') AS processing,
            count(*) FILTER (WHERE status = 'received') AS received,
            count(*) FILTER (WHERE status = 'dead') AS dead
        FROM events
        WHERE workspace_id = :ws
        """
    )
    row = (await db.execute(counts_sql, {"ws": ws_uuid})).mappings().one()

    consumer_sql = text(
        """
        SELECT
            count(*) AS consumer_applied,
            coalesce(sum((canonical->>'amount_cents')::bigint), 0) AS consumer_revenue_cents
        FROM consumer_demo.ledger
        WHERE workspace_id = :ws
        """
    )
    c_row = (await db.execute(consumer_sql, {"ws": ws_uuid})).mappings().one()

    cases_sql = text(
        """
        SELECT count(*) FILTER (WHERE state NOT IN ('resolved', 'closed')) AS open_cases,
               count(*) FILTER (WHERE state = 'resolved') AS resolved_cases
        FROM heal_cases
        WHERE workspace_id = :ws
        """
    )
    hc_row = (await db.execute(cases_sql, {"ws": ws_uuid})).mappings().one()
    ws_row = (
        (
            await db.execute(
                text(
                    """
                SELECT autonomy_level, llm_enabled, llm_spent_micros, llm_budget_micros
                FROM workspaces WHERE id = :ws
                """
                ),
                {"ws": ws_uuid},
            )
        )
        .mappings()
        .first()
    )

    return {
        "workspace_id": workspace_id,
        "settings": {
            "autonomy_level": ws_row["autonomy_level"] if ws_row else "L1",
            "llm_enabled": bool(ws_row["llm_enabled"]) if ws_row else True,
            "llm_spent_micros": int(ws_row["llm_spent_micros"]) if ws_row else 0,
            "llm_budget_micros": int(ws_row["llm_budget_micros"]) if ws_row else 500_000,
        },
        "ledger": {
            "emitted": int(row["total_events"]),
            "delivered": int(row["delivered"]),
            "quarantined": int(row["quarantined"]),
            "held": int(row["held"]),
            "processing": int(row["processing"]),
            "received": int(row["received"]),
            "dead": int(row["dead"]),
            "consumer_applied": int(c_row["consumer_applied"]),
            "consumer_revenue_cents": int(c_row["consumer_revenue_cents"]),
        },
        "heal_cases": {
            "open": int(hc_row["open_cases"]),
            "resolved": int(hc_row["resolved_cases"]),
        },
    }
