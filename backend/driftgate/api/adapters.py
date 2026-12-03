from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.adapters.pg.models import Adapter, AdapterVersion, AuditLog
from driftgate.domain.ids import uuid7

router = APIRouter(prefix="/api/adapters", tags=["adapters"])


@router.get("")
async def list_adapters(
    db: Annotated[AsyncSession, Depends(get_db)],
    workspace_id: Annotated[str, Query()],
) -> dict:
    try:
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    rows = (
        (await db.execute(select(Adapter).where(Adapter.workspace_id == ws_uuid))).scalars().all()
    )
    items = []
    for ad in rows:
        active_ver = None
        if ad.active_version_id:
            active_ver = (
                await db.execute(
                    select(AdapterVersion).where(AdapterVersion.id == ad.active_version_id)
                )
            ).scalar_one_or_none()
        items.append(
            {
                "id": str(ad.id),
                "source_id": str(ad.source_id),
                "event_type": ad.event_type,
                "active_version_no": active_ver.version_no if active_ver else None,
                "origin": active_ver.origin if active_ver else None,
                "risk_tier": active_ver.risk_tier if active_ver else None,
                "pr_url": active_ver.pr_url if active_ver else None,
            }
        )
    return {"items": items}


@router.get("/{adapter_id}/versions")
async def list_adapter_versions(
    adapter_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        a_uuid = UUID(adapter_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid adapter_id") from exc

    rows = (
        (
            await db.execute(
                select(AdapterVersion)
                .where(AdapterVersion.adapter_id == a_uuid)
                .order_by(desc(AdapterVersion.version_no))
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": str(v.id),
                "version_no": v.version_no,
                "status": v.status,
                "origin": v.origin,
                "risk_tier": v.risk_tier,
                "mapping": v.mapping,
                "rendered_code": v.rendered_code,
                "rendered_tests": v.rendered_tests,
                "pr_url": v.pr_url,
                "activated_at": v.activated_at.isoformat() if v.activated_at else None,
            }
            for v in rows
        ]
    }


@router.post("/{adapter_id}/rollback")
async def rollback_adapter(
    adapter_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        a_uuid = UUID(adapter_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid adapter_id") from exc

    ad = (await db.execute(select(Adapter).where(Adapter.id == a_uuid))).scalar_one_or_none()
    if ad is None or not ad.active_version_id:
        raise HTTPException(status_code=404, detail="Active adapter not found")

    cur = (
        await db.execute(select(AdapterVersion).where(AdapterVersion.id == ad.active_version_id))
    ).scalar_one()
    if not cur.parent_id:
        raise HTTPException(status_code=409, detail="Baseline version cannot be rolled back")

    await db.execute(
        text("UPDATE adapter_versions SET status = 'rolled_back' WHERE id = :cid"),
        {"cid": cur.id},
    )
    await db.execute(
        text("UPDATE adapter_versions SET status = 'active' WHERE id = :pid"),
        {"pid": cur.parent_id},
    )
    ad.active_version_id = cur.parent_id
    db.add(
        AuditLog(
            id=uuid7(),
            workspace_id=ad.workspace_id,
            actor="operator",
            action="adapter_rollback",
            subject=str(ad.id),
            detail={"from_version": cur.version_no, "restored_id": str(cur.parent_id)},
        )
    )
    await db.commit()
    return {"status": "rolled_back", "active_version_id": str(cur.parent_id)}
