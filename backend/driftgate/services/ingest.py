import hashlib
import hmac
import json
import zlib
from uuid import UUID

from fastapi import Request
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.models import EdgeRejection, Event, EventLog, Source, Workspace
from driftgate.adapters.pg.secrets import decrypt_secret
from driftgate.config import settings
from driftgate.domain.dedup import extract_dedup_and_type
from driftgate.domain.hmac import SignatureError, verify_hmac_signature
from driftgate.domain.ids import uuid7


class IngressError(Exception):
    def __init__(self, status_code: int, title: str, detail: str) -> None:
        self.status_code = status_code
        self.title = title
        self.detail = detail
        super().__init__(detail)


async def read_capped_body(request: Request, max_bytes: int) -> bytes:
    """Stream-read request body with hard byte cap (handles gzip within same cap)."""
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise IngressError(413, "Payload Too Large", f"Body exceeds {max_bytes} bytes")
        chunks.append(chunk)

    raw = b"".join(chunks)
    if request.headers.get("content-encoding", "").lower() == "gzip":
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        out = decompressor.decompress(raw, max_bytes + 1)
        if len(out) > max_bytes or decompressor.unconsumed_tail:
            raise IngressError(413, "Payload Too Large", "Decompressed gzip exceeds cap")
        return out
    return raw


async def record_edge_rejection(
    db: AsyncSession,
    *,
    workspace_id: UUID | None,
    source_id: UUID | None,
    reason: str,
) -> None:
    db.add(EdgeRejection(id=uuid7(), workspace_id=workspace_id, source_id=source_id, reason=reason))
    await db.commit()


async def ingest_webhook(
    *,
    db: AsyncSession,
    workspace_id_str: str,
    source_name: str,
    request: Request,
) -> tuple[UUID, bool]:
    """Verify HMAC on raw bytes, persist durably, notify pipeline; return (event_id, dup)."""
    try:
        workspace_id = UUID(workspace_id_str)
    except ValueError as exc:
        raise IngressError(404, "Not Found", "Unknown workspace or source") from exc

    stmt = (
        select(Source, Workspace)
        .join(Workspace, Workspace.id == Source.workspace_id)
        .where(Workspace.id == workspace_id, Source.name == source_name)
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        # Constant-time dummy work could be added; return uniform 404
        _ = hmac.compare_digest(b"a", b"b")
        raise IngressError(404, "Not Found", "Unknown workspace or source")

    source, _workspace = row
    raw_body = await read_capped_body(request, settings.ingress_max_body_bytes)

    sig_header = (
        request.headers.get("payflow-signature")
        or request.headers.get("x-driftgate-signature")
        or request.headers.get("x-webhook-signature")
        or ""
    )
    secret = decrypt_secret(source.signing_secret_enc, settings.secret_key)

    try:
        verify_hmac_signature(
            secret=secret,
            header=sig_header,
            raw_body=raw_body,
            tolerance_seconds=settings.signature_tolerance_seconds,
        )
    except SignatureError as exc:
        await record_edge_rejection(
            db, workspace_id=workspace_id, source_id=source.id, reason="invalid_signature"
        )
        raise IngressError(401, "Unauthorized", str(exc)) from exc

    body_sha = hashlib.sha256(raw_body).hexdigest()
    dedup_key, external_id, event_type = extract_dedup_and_type(raw_body)
    event_id = uuid7()

    safe_headers = {
        k.lower(): v
        for k, v in request.headers.items()
        if k.lower() in {"content-type", "payflow-signature", "x-driftgate-signature", "user-agent"}
    }

    insert_stmt = (
        pg_insert(Event)
        .values(
            id=event_id,
            workspace_id=workspace_id,
            source_id=source.id,
            external_id=external_id,
            dedup_key=dedup_key,
            event_type=event_type,
            headers=safe_headers,
            raw_body=raw_body,
            body_sha256=body_sha,
            status="received",
        )
        .on_conflict_do_nothing(constraint="events_dedup")
        .returning(Event.id)
    )
    inserted_id = (await db.execute(insert_stmt)).scalar_one_or_none()
    if inserted_id is None:
        existing_id = (
            await db.execute(
                select(Event.id).where(Event.source_id == source.id, Event.dedup_key == dedup_key)
            )
        ).scalar_one()
        await db.commit()
        return existing_id, True

    db.add(
        EventLog(
            id=uuid7(),
            event_id=event_id,
            kind="received",
            detail={"source": source_name, "body_sha256": body_sha},
        )
    )
    await db.execute(
        text("SELECT pg_notify('dg_events', :payload)"),
        {"payload": json.dumps({"event_id": str(event_id), "workspace_id": str(workspace_id)})},
    )
    await db.commit()
    return event_id, False
