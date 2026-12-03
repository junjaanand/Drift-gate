from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.services.ingest import IngressError, ingest_webhook

router = APIRouter(tags=["ingress"])


@router.post("/i/{workspace}/{source}")
async def receive_webhook(
    workspace: str,
    source: str,
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    try:
        event_id, duplicate = await ingest_webhook(
            db=db,
            workspace_id_str=workspace,
            source_name=source,
            request=request,
        )
    except IngressError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            media_type="application/problem+json",
            content={
                "type": f"https://driftgate.dev/errors/{exc.status_code}",
                "title": exc.title,
                "status": exc.status_code,
                "detail": exc.detail,
            },
        )

    return JSONResponse(
        status_code=200,
        headers={"X-DriftGate-Event-Id": str(event_id)},
        content={"status": "duplicate" if duplicate else "accepted", "event_id": str(event_id)},
    )
