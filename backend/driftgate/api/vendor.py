import json
from typing import Annotated, Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.adapters.pg.models import Source
from driftgate.adapters.pg.secrets import decrypt_secret
from driftgate.config import settings
from driftgate.domain.hmac import build_signature_header

router = APIRouter(prefix="/api/vendor", tags=["vendor"])


class TrafficTriggerRequest(BaseModel):
    workspace_id: str
    scenario: str = "v1"
    count: int = Field(default=5, ge=1, le=50)


class ConsumerChaosRequest(BaseModel):
    mode: str = "normal"
    fault_count: int = Field(default=5, ge=0, le=50)


class InjectPayloadRequest(BaseModel):
    workspace_id: str
    source: str = "payflow"
    payload: dict[str, Any]


@router.post("/traffic")
async def trigger_vendor_traffic(req: TrafficTriggerRequest) -> dict:
    """Ask PayFlow simulator to emit N signed webhooks into this workspace."""
    vendor_base = settings.vendor_sim_url.rstrip("/")
    consumer_base = settings.consumer_demo_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            if req.scenario == "s11_mixed_burst":
                cr = await client.post(
                    f"{consumer_base}/control/chaos",
                    json={"mode": "429", "fault_count": 5},
                )
                cr.raise_for_status()
                scenarios = ["s1_rename_nest"] * 10 + ["v1"] * 5
            else:
                scenarios = [req.scenario] * req.count

            results = []
            for idx, sc in enumerate(scenarios):
                r = await client.post(
                    f"{vendor_base}/control/emit",
                    json={
                        "workspace_id": req.workspace_id,
                        "scenario": sc,
                        "amount_cents": 2500 + idx * 100,
                        "ingest_base": settings.driftgate_ingest_base,
                    },
                )
                r.raise_for_status()
                results.append(r.json())
        return {"emitted": len(results), "scenario": req.scenario, "results": results}
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Simulator upstream error: {exc}") from exc


@router.post("/consumer-chaos")
async def set_consumer_chaos(req: ConsumerChaosRequest) -> dict:
    """Toggle simulated 429 / 503 / 422 fault bursts on the built-in consumer."""
    consumer_base = settings.consumer_demo_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.post(
                f"{consumer_base}/control/chaos",
                json={"mode": req.mode, "fault_count": req.fault_count},
            )
            r.raise_for_status()
        return r.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Consumer upstream error: {exc}") from exc


@router.post("/inject")
async def inject_custom_payload(
    req: InjectPayloadRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Custom Payload Lab: send user-edited JSON through the real signed ingress path."""
    try:
        ws_uuid = UUID(req.workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    source = (
        await db.execute(
            select(Source).where(Source.workspace_id == ws_uuid, Source.name == req.source)
        )
    ).scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    raw_body = json.dumps(req.payload, separators=(",", ":")).encode("utf-8")
    if len(raw_body) > settings.ingress_max_body_bytes:
        raise HTTPException(status_code=413, detail="Payload exceeds size cap")

    secret = decrypt_secret(source.signing_secret_enc, settings.secret_key)
    sig_header = build_signature_header(secret, raw_body)

    ingest_base = settings.driftgate_ingest_base.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                f"{ingest_base}/i/{req.workspace_id}/{req.source}",
                content=raw_body,
                headers={"Content-Type": "application/json", "PayFlow-Signature": sig_header},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Ingress forwarding failed: {exc}") from exc
    return {
        "status_code": resp.status_code,
        "event_id": resp.headers.get("X-DriftGate-Event-Id"),
        "body": resp.json() if resp.content else None,
    }
