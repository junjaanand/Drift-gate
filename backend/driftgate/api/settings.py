from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.adapters.pg.models import AuditLog, Workspace
from driftgate.domain.ids import uuid7

router = APIRouter(prefix="/api/settings", tags=["settings"])


class AutonomySettingsRequest(BaseModel):
    workspace_id: str
    autonomy_level: str = Field(pattern=r"^L[0-3]$")
    llm_enabled: bool | None = None


@router.post("/autonomy")
async def update_autonomy_settings(
    req: AutonomySettingsRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        ws_uuid = UUID(req.workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    ws = (await db.execute(select(Workspace).where(Workspace.id == ws_uuid))).scalar_one_or_none()
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    ws.autonomy_level = req.autonomy_level
    if req.llm_enabled is not None:
        ws.llm_enabled = req.llm_enabled

    db.add(
        AuditLog(
            id=uuid7(),
            workspace_id=ws.id,
            actor="operator",
            action="update_settings",
            subject=str(ws.id),
            detail={"autonomy_level": ws.autonomy_level, "llm_enabled": ws.llm_enabled},
        )
    )
    await db.commit()
    return {
        "workspace_id": str(ws.id),
        "autonomy_level": ws.autonomy_level,
        "llm_enabled": ws.llm_enabled,
    }
