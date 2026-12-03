import hashlib
import json
import re
from typing import Annotated, Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.adapters.pg.models import (
    Adapter,
    AdapterVersion,
    AuditLog,
    CanonicalType,
    Source,
    Workspace,
)
from driftgate.adapters.pg.secrets import decrypt_secret, encrypt_secret
from driftgate.config import settings
from driftgate.domain.dsl import derive_input_contract
from driftgate.domain.hmac import SignatureError, build_signature_header, verify_hmac_signature
from driftgate.domain.ids import uuid7
from driftgate.domain.ssrf import SSRFError, validate_outbound_url

router = APIRouter(prefix="/api/sources", tags=["sources"])

SOURCE_TEMPLATES: dict[str, dict[str, Any]] = {
    "stripe_charge": {
        "id": "stripe_charge",
        "label": "Stripe Invoice / Charge",
        "source_name": "stripe",
        "event_type": "charge.succeeded",
        "ordering_key_paths": ["$.data.object.id", "$.data.object.charge_id"],
        "canonical_schema": {
            "type": "object",
            "required": ["id", "charge_id", "amount_cents", "currency", "customer_id", "status"],
            "properties": {
                "id": {"type": "string"},
                "charge_id": {"type": "string"},
                "amount_cents": {"type": "integer", "minimum": 1},
                "currency": {"type": "string"},
                "customer_id": {"type": "string"},
                "status": {"type": "string", "enum": ["succeeded", "pending", "failed"]},
            },
        },
        "baseline_mapping": {
            "dsl": "driftgate.map/1",
            "fields": {
                "id": {"from": ["$.id"]},
                "charge_id": {"from": ["$.data.object.id"]},
                "amount_cents": {"from": ["$.data.object.amount"]},
                "currency": {"from": ["$.data.object.currency"], "transforms": [{"op": "upper"}]},
                "customer_id": {"from": ["$.data.object.customer"]},
                "status": {"from": ["$.data.object.status"]},
            },
        },
        "sample_v1": {
            "id": "evt_stripe_v1_001",
            "type": "charge.succeeded",
            "data": {
                "object": {
                    "id": "ch_stripe_901",
                    "amount": 4900,
                    "currency": "usd",
                    "customer": "cus_stripe_42",
                    "status": "succeeded",
                }
            },
        },
        "sample_drifted": {
            "id": "evt_stripe_v2_001",
            "type": "charge.succeeded",
            "data": {
                "object": {
                    "id": "ch_stripe_902",
                    "amount_captured": 6400,
                    "currency": "usd",
                    "customer_ref": {"id": "cus_stripe_99"},
                    "status": "succeeded",
                }
            },
        },
    },
    "github_pr": {
        "id": "github_pr",
        "label": "GitHub Pull Request",
        "source_name": "github",
        "event_type": "pull_request.opened",
        "ordering_key_paths": ["$.pull_request.id", "$.pr.id"],
        "canonical_schema": {
            "type": "object",
            "required": ["id", "repo", "pr_number", "author", "state"],
            "properties": {
                "id": {"type": "string"},
                "repo": {"type": "string"},
                "pr_number": {"type": "integer", "minimum": 1},
                "author": {"type": "string"},
                "state": {"type": "string", "enum": ["open", "closed", "merged"]},
            },
        },
        "baseline_mapping": {
            "dsl": "driftgate.map/1",
            "fields": {
                "id": {"from": ["$.id"]},
                "repo": {"from": ["$.repository.full_name"]},
                "pr_number": {"from": ["$.pull_request.number"]},
                "author": {"from": ["$.pull_request.user.login"]},
                "state": {"from": ["$.pull_request.state"]},
            },
        },
        "sample_v1": {
            "id": "gh_evt_101",
            "type": "pull_request.opened",
            "repository": {"full_name": "acme/billing-api"},
            "pull_request": {
                "id": "pr_101",
                "number": 42,
                "state": "open",
                "user": {"login": "dev_a"},
            },
        },
        "sample_drifted": {
            "id": "gh_evt_202",
            "type": "pull_request.opened",
            "repository": {"full_name": "acme/billing-api"},
            "pull_request": {
                "id": "pr_202",
                "num": "43",
                "state": "opened",
                "author_handle": "dev_b",
            },
        },
    },
    "shopify_order": {
        "id": "shopify_order",
        "label": "Shopify Order Created",
        "source_name": "shopify",
        "event_type": "orders.create",
        "ordering_key_paths": ["$.order_id", "$.order.id"],
        "canonical_schema": {
            "type": "object",
            "required": ["id", "order_id", "total_cents", "currency", "customer_email"],
            "properties": {
                "id": {"type": "string"},
                "order_id": {"type": "string"},
                "total_cents": {"type": "integer", "minimum": 1},
                "currency": {"type": "string"},
                "customer_email": {"type": "string"},
            },
        },
        "baseline_mapping": {
            "dsl": "driftgate.map/1",
            "fields": {
                "id": {"from": ["$.id"]},
                "order_id": {"from": ["$.order_id"]},
                "total_cents": {"from": ["$.total_price_cents"]},
                "currency": {"from": ["$.currency"]},
                "customer_email": {"from": ["$.email"]},
            },
        },
        "sample_v1": {
            "id": "shp_evt_100",
            "type": "orders.create",
            "order_id": "ord_100",
            "total_price_cents": 8900,
            "currency": "USD",
            "email": "buyer@example.com",
        },
        "sample_drifted": {
            "id": "shp_evt_200",
            "type": "orders.create",
            "order": {"id": "ord_200"},
            "total_price": "89.50",
            "currency": "USD",
            "customer": {"email": "buyer@example.com"},
        },
    },
}


class CreateSourceRequest(BaseModel):
    workspace_id: str
    name: str = Field(min_length=2, max_length=64)
    event_type: str = Field(min_length=2, max_length=128)
    signing_secret: str = Field(default="custom_webhook_secret", min_length=4, max_length=128)
    destination_url: str | None = None
    ordering_key_paths: list[str] = Field(default_factory=list)
    canonical_schema: dict[str, Any]
    baseline_mapping: dict[str, Any]


class TestSendRequest(BaseModel):
    workspace_id: str
    source: str
    payload: dict[str, Any]


@router.get("/templates")
async def list_source_templates() -> dict:
    """Return curated webhook contract presets for fast custom-source onboarding."""
    return {"items": list(SOURCE_TEMPLATES.values())}


@router.get("")
async def list_workspace_sources(
    db: Annotated[AsyncSession, Depends(get_db)],
    workspace_id: str = Query(...),
) -> dict:
    try:
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    rows = (
        await db.execute(
            select(Source).where(Source.workspace_id == ws_uuid).order_by(Source.name.asc())
        )
    ).scalars().all()
    sink_logs = (
        await db.execute(
            select(AuditLog)
            .where(AuditLog.workspace_id == ws_uuid, AuditLog.action == "sink_delivered")
            .order_by(desc(AuditLog.at))
            .limit(25)
        )
    ).scalars().all()

    items = []
    for src in rows:
        ad_rows = (
            await db.execute(select(Adapter).where(Adapter.source_id == src.id))
        ).scalars().all()
        items.append(
            {
                "id": str(src.id),
                "name": src.name,
                "ingest_path": f"/i/{workspace_id}/{src.name}",
                "destination_url": src.destination_url,
                "ordering_mode": src.ordering_mode,
                "ordering_key_paths": src.ordering_key_paths,
                "signing_secret": decrypt_secret(src.signing_secret_enc, settings.secret_key),
                "event_types": [a.event_type for a in ad_rows],
            }
        )

    return {
        "items": items,
        "sink_deliveries": [
            {
                "id": str(log.id),
                "at": log.at.isoformat() if log.at else None,
                "subject": log.subject,
                "detail": log.detail,
            }
            for log in sink_logs
        ],
    }


@router.post("")
async def create_custom_source(
    req: CreateSourceRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Register a real custom webhook source, canonical schema, and baseline v1 adapter."""
    try:
        ws_uuid = UUID(req.workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    ws = (await db.execute(select(Workspace).where(Workspace.id == ws_uuid))).scalar_one_or_none()
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    clean_name = re.sub(r"[^a-zA-Z0-9_-]", "_", req.name.strip().lower())
    if len(clean_name) < 2:
        raise HTTPException(status_code=400, detail="Invalid source name")

    existing = (
        await db.execute(
            select(Source).where(Source.workspace_id == ws_uuid, Source.name == clean_name)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"Source {clean_name!r} already exists")

    ingest_base = settings.driftgate_ingest_base.rstrip("/")
    default_sink = f"{ingest_base}/api/sources/sink/{req.workspace_id}"
    dest_url = (req.destination_url or "").strip() or default_sink
    sink_prefix = f"{ingest_base}/api/sources/sink/"
    try:
        allow_hosts = (
            {"127.0.0.1", "localhost", "consumer-demo"}
            if settings.demo_mode and dest_url.startswith(sink_prefix)
            else None
        )
        validate_outbound_url(dest_url, demo_mode=settings.demo_mode, allowlist_hosts=allow_hosts)
    except SSRFError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid destination_url: {exc}") from exc

    fields_map = req.baseline_mapping.get("fields")
    if not isinstance(fields_map, dict) or not fields_map:
        raise HTTPException(status_code=400, detail="baseline_mapping.fields must be non-empty")

    src_id = uuid7()
    ctype_id = uuid7()
    ad_id = uuid7()
    ver_id = uuid7()

    src = Source(
        id=src_id,
        workspace_id=ws_uuid,
        name=clean_name,
        signing_secret_enc=encrypt_secret(req.signing_secret, settings.secret_key),
        downstream_signing_secret_enc=encrypt_secret(
            settings.downstream_default_secret, settings.secret_key
        ),
        docs_url=None,
        destination_url=dest_url,
        ordering_mode="per_key" if req.ordering_key_paths else "relaxed",
        ordering_key_paths=req.ordering_key_paths,
    )
    ctype = CanonicalType(
        id=ctype_id,
        workspace_id=ws_uuid,
        name=req.event_type,
        version=1,
        json_schema=req.canonical_schema,
        invariants=[],
    )
    mapping_obj = {"dsl": "driftgate.map/1", "fields": req.baseline_mapping["fields"]}
    mapping_bytes = json.dumps(mapping_obj, sort_keys=True).encode("utf-8")
    ver = AdapterVersion(
        id=ver_id,
        adapter_id=ad_id,
        version_no=1,
        mapping=mapping_obj,
        mapping_hash=hashlib.sha256(mapping_bytes).hexdigest(),
        input_contract=derive_input_contract(mapping_obj),
        status="active",
        origin="human",
        risk_tier="R0",
    )

    db.add_all([src, ctype])
    await db.flush()

    adapter = Adapter(
        id=ad_id,
        workspace_id=ws_uuid,
        source_id=src_id,
        event_type=req.event_type,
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
        "id": str(src_id),
        "name": clean_name,
        "event_type": req.event_type,
        "ingest_path": f"/i/{req.workspace_id}/{clean_name}",
        "destination_url": dest_url,
        "signing_secret": req.signing_secret,
    }


@router.post("/test-send")
async def test_send_signed_webhook(
    req: TestSendRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Sign any payload with the source secret and return an inspectable trace."""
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
    secret = decrypt_secret(source.signing_secret_enc, settings.secret_key)
    sig_header = build_signature_header(secret, raw_body)
    ingest_url = f"{settings.driftgate_ingest_base.rstrip('/')}/i/{req.workspace_id}/{req.source}"

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                ingest_url,
                content=raw_body,
                headers={"Content-Type": "application/json", "X-DriftGate-Signature": sig_header},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Ingress error: {exc}") from exc

    return {
        "status_code": resp.status_code,
        "event_id": resp.headers.get("X-DriftGate-Event-Id"),
        "body": resp.json() if resp.content else None,
        "signature_header": sig_header,
    }


@router.post("/sink/{workspace_id}")
async def receive_custom_sink_delivery(
    workspace_id: str,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Built-in inspectable downstream HTTP receiver verifying X-DriftGate-Signature."""
    try:
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    raw_body = await request.body()
    sig_header = request.headers.get("x-driftgate-signature", "")
    try:
        verify_hmac_signature(
            secret=settings.downstream_default_secret,
            header=sig_header,
            raw_body=raw_body,
            tolerance_seconds=settings.signature_tolerance_seconds,
        )
    except SignatureError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    payload = json.loads(raw_body.decode("utf-8"))
    event_id = request.headers.get("x-driftgate-event-id", "unknown")
    db.add(
        AuditLog(
            id=uuid7(),
            workspace_id=ws_uuid,
            actor="driftgate-pipeline",
            action="sink_delivered",
            subject=event_id,
            detail={
                "event_id": event_id,
                "healed": request.headers.get("x-driftgate-healed") == "true",
                "adapter_version": request.headers.get("x-driftgate-adapter-version", "v1"),
                "replay": request.headers.get("x-driftgate-replay") == "true",
                "canonical": payload,
            },
        )
    )
    await db.commit()
    return {"status": "received", "event_id": event_id}
