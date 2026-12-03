import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.adapters.pg.models import (
    Adapter,
    AdapterVersion,
    CanonicalType,
    Source,
    Workspace,
)
from driftgate.adapters.pg.secrets import encrypt_secret
from driftgate.config import settings
from driftgate.domain.ids import uuid7
from driftgate.domain.models import PaymentSucceeded

router = APIRouter(prefix="/api/demo", tags=["demo"])

DEFAULT_PAYMENT_MAPPING = {
    "dsl": "driftgate.map/1",
    "fields": {
        "id": {"from": ["$.id"]},
        "charge_id": {"from": ["$.data.charge_id"]},
        "amount_cents": {"from": ["$.data.amount"]},
        "currency": {"from": ["$.data.currency"]},
        "customer_id": {"from": ["$.data.customer_id"]},
        "status": {"from": ["$.data.status"]},
        "occurred_at": {
            "from": ["$.created"],
            "transforms": [{"op": "parse_datetime", "formats": ["epoch_s"]}, {"op": "to_iso"}],
        },
    },
}


@router.post("/session")
async def create_demo_session(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, str]:
    """Provision an isolated ephemeral workspace with PayFlow source and v1 adapter."""
    ws_id = uuid7()
    src_id = uuid7()
    ctype_id = uuid7()
    adapter_id = uuid7()
    ver_id = uuid7()

    upstream_secret = "payflow_demo_secret"
    downstream_secret = settings.downstream_default_secret

    ws = Workspace(
        id=ws_id,
        expires_at=datetime.now(UTC) + timedelta(hours=settings.workspace_ttl_hours),
        demo=True,
        autonomy_level="L1",
    )
    src = Source(
        id=src_id,
        workspace_id=ws_id,
        name="payflow",
        signing_secret_enc=encrypt_secret(upstream_secret, settings.secret_key),
        downstream_signing_secret_enc=encrypt_secret(downstream_secret, settings.secret_key),
        docs_url=f"{settings.vendor_sim_url.rstrip('/')}/changelog",
        destination_url=f"{settings.consumer_demo_url.rstrip('/')}/events",
        ordering_mode="per_key",
        ordering_key_paths=["$.data.charge_id", "$.data.charge.id"],
    )
    ctype = CanonicalType(
        id=ctype_id,
        workspace_id=ws_id,
        name="payment.succeeded",
        version=1,
        json_schema=PaymentSucceeded.model_json_schema(),
        invariants=[
            {
                "kind": "temporal_window",
                "field": "occurred_at",
                "max_past_hours": 24,
                "max_future_minutes": 5,
            },
            {
                "kind": "line_items_sum",
                "canonical_total_field": "amount_cents",
                "items_path": "$.data.line_items",
            },
        ],
    )
    mapping_bytes = json.dumps(DEFAULT_PAYMENT_MAPPING, sort_keys=True).encode("utf-8")
    ver = AdapterVersion(
        id=ver_id,
        adapter_id=adapter_id,
        version_no=1,
        mapping=DEFAULT_PAYMENT_MAPPING,
        mapping_hash=hashlib.sha256(mapping_bytes).hexdigest(),
        input_contract={"required": ["$.id", "$.data.charge_id", "$.data.amount"]},
        status="active",
        origin="human",
        risk_tier="R0",
    )
    db.add(ws)
    await db.flush()
    db.add_all([src, ctype])
    await db.flush()

    adapter = Adapter(
        id=adapter_id,
        workspace_id=ws_id,
        source_id=src_id,
        event_type="payment.succeeded",
        canonical_type_id=ctype_id,
        active_version_id=None,
    )
    db.add(adapter)
    await db.flush()

    db.add(ver)
    await db.flush()

    adapter.active_version_id = ver_id
    await db.commit()

    return {
        "workspace_id": str(ws_id),
        "source": "payflow",
        "ingest_path": f"/i/{ws_id}/payflow",
        "signing_secret": upstream_secret,
    }


@router.post("/reset")
async def reset_demo_session(
    db: Annotated[AsyncSession, Depends(get_db)],
    workspace_id: str = Query(...),
) -> dict[str, str]:
    """Delete an existing demo workspace and bootstrap a clean replacement."""
    from uuid import UUID

    try:
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    await db.execute(delete(Workspace).where(Workspace.id == ws_uuid, Workspace.demo.is_(True)))
    await db.commit()
    return await create_demo_session(db=db)
