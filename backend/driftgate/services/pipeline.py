import json
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.models import (
    Adapter,
    AdapterVersion,
    CanonicalType,
    Event,
    EventLog,
    FieldProfile,
    GoldenSample,
    HealCase,
    Source,
)
from driftgate.adapters.pg.secrets import decrypt_secret
from driftgate.config import settings
from driftgate.domain.diffing import update_profile_stats
from driftgate.domain.dsl import (
    evaluate_invariants,
    evaluate_mapping,
    flatten_leaf_types,
    resolve_path,
)
from driftgate.domain.hmac import build_signature_header
from driftgate.domain.ids import uuid7
from driftgate.domain.models import PaymentSucceeded, RefundCreated
from driftgate.domain.retry import (
    BREAKER_FAILURE_THRESHOLD,
    BREAKER_OPEN_SECONDS,
    MAX_DELIVERY_ATTEMPTS,
    compute_backoff_seconds,
    is_transient_status,
)
from driftgate.domain.ssrf import SSRFError, validate_outbound_url
from driftgate.services.detector import sentinel_evaluate_and_open

CANONICAL_MODELS = {
    "payment.succeeded": PaymentSucceeded,
    "refund.created": RefundCreated,
}

# Per-process lightweight circuit breaker (reset on success)
_BREAKER_STATE: dict[UUID, dict[str, Any]] = {}


def _is_in_canary_window(adapter_ver: AdapterVersion) -> bool:
    if not adapter_ver.activated_at or adapter_ver.parent_id is None:
        return False
    age = (datetime.now(UTC) - adapter_ver.activated_at).total_seconds()
    stats = adapter_ver.canary_stats or {"total": 0, "bad": 0}
    return age <= 120.0 and int(stats.get("total", 0)) < 50


async def _record_canary_outcome(
    db: AsyncSession,
    *,
    adapter_ver: AdapterVersion,
    is_non_transient_failure: bool,
) -> None:
    """Canary watch (next 50 events or 2 min): persisted on AdapterVersion; rolls back >2%."""
    if not _is_in_canary_window(adapter_ver):
        return
    prev = adapter_ver.canary_stats or {}
    total = int(prev.get("total", 0)) + 1
    bad = int(prev.get("bad", 0)) + (1 if is_non_transient_failure else 0)
    adapter_ver.canary_stats = {"total": total, "bad": bad}

    if bad > 0 and (bad / total) > 0.02 and total >= 5:
        from driftgate.services.heal_engine import rollback_heal_case

        hc = (
            await db.execute(
                select(HealCase).where(HealCase.candidate_version_id == adapter_ver.id)
            )
        ).scalar_one_or_none()
        if hc is not None:
            await rollback_heal_case(db, case_id=hc.id, actor="canary_auto_rollback")


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, datetime):
        return obj.astimezone(UTC).isoformat().replace("+00:00", "Z")
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _breaker_allows(source_id: UUID) -> bool:
    st = _BREAKER_STATE.get(source_id)
    if not st or not st.get("open_until"):
        return True
    if time.monotonic() >= st["open_until"]:
        return True  # Half-open probe
    return False


def _record_breaker_success(source_id: UUID) -> None:
    _BREAKER_STATE.pop(source_id, None)


def _record_breaker_failure(source_id: UUID) -> None:
    st = _BREAKER_STATE.setdefault(source_id, {"failures": 0, "open_until": None})
    st["failures"] += 1
    if st["failures"] >= BREAKER_FAILURE_THRESHOLD:
        st["open_until"] = time.monotonic() + BREAKER_OPEN_SECONDS


async def _notify_event(db: AsyncSession, event: Event, kind: str) -> None:
    payload = json.dumps(
        {
            "type": "event.status",
            "workspace_id": str(event.workspace_id),
            "event_id": str(event.id),
            "status": event.status,
            "kind": kind,
        }
    )
    await db.execute(text("SELECT pg_notify('dg_events', :p)"), {"p": payload})


async def _quarantine_event(
    db: AsyncSession,
    event: Event,
    *,
    kind: str,
    message: str,
    extra: dict[str, Any] | None = None,
) -> None:
    event.status = "quarantined"
    event.locked_by = None
    event.locked_until = None
    event.error = {"kind": kind, "message": message, **(extra or {})}
    db.add(EventLog(id=uuid7(), event_id=event.id, kind=f"quarantined:{kind}", detail=event.error))
    await _notify_event(db, event, f"quarantined:{kind}")
    if kind in {"structural", "canonical", "semantic", "consumer_rejected"}:
        await sentinel_evaluate_and_open(db, event)


async def _record_golden_and_profiles(
    db: AsyncSession,
    *,
    adapter_id: UUID,
    raw_parsed: dict[str, Any],
    canonical: dict[str, Any],
    shape_fp: str,
) -> None:
    existing_g = (
        await db.execute(
            text("SELECT count(*) FROM golden_samples WHERE adapter_id = :aid"),
            {"aid": adapter_id},
        )
    ).scalar_one()
    if int(existing_g) < 50:
        db.add(
            GoldenSample(
                id=uuid7(),
                adapter_id=adapter_id,
                raw=raw_parsed,
                expected_canonical=canonical,
                shape_fp=shape_fp,
            )
        )

    for fname, val in canonical.items():
        fp = (
            await db.execute(
                select(FieldProfile).where(
                    FieldProfile.adapter_id == adapter_id,
                    FieldProfile.canonical_field == fname,
                )
            )
        ).scalar_one_or_none()
        if fp is None:
            stats = update_profile_stats(None, [val])
            db.add(
                FieldProfile(
                    id=uuid7(),
                    adapter_id=adapter_id,
                    canonical_field=fname,
                    profile=stats,
                    n=stats["n"],
                )
            )
        else:
            stats = update_profile_stats(fp.profile, [val])
            fp.profile = stats
            fp.n = stats["n"]
            fp.updated_at = datetime.now(UTC)


async def _update_drain_progress(db: AsyncSession, event: Event) -> None:
    if not event.heal_case_id:
        return
    case = (
        await db.execute(select(HealCase).where(HealCase.id == event.heal_case_id))
    ).scalar_one_or_none()
    if case and case.state == "draining":
        case.drained += 1
        remaining = (
            await db.execute(
                text(
                    """
                    SELECT count(*) FROM events
                    WHERE heal_case_id = :hc
                      AND status IN ('quarantined', 'held', 'received', 'processing')
                    """
                ),
                {"hc": case.id},
            )
        ).scalar_one()
        if int(remaining) == 0:
            case.state = "resolved"
            case.resolved_at = datetime.now(UTC)
            case.version += 1
            await db.execute(
                text("SELECT pg_notify('dg_events', :p)"),
                {
                    "p": json.dumps(
                        {
                            "type": "heal.state",
                            "workspace_id": str(case.workspace_id),
                            "heal_case_id": str(case.id),
                            "state": "resolved",
                        }
                    )
                },
            )


async def claim_event_batch(db: AsyncSession, worker_id: str, limit: int = 50) -> list[Event]:
    """Claim leased batch via FOR UPDATE SKIP LOCKED without holding a long transaction."""
    sql = text(
        """
        WITH picked AS (
            SELECT id FROM events
            WHERE status = 'received' AND next_attempt_at <= now()
            ORDER BY received_at, id
            LIMIT :limit
            FOR UPDATE SKIP LOCKED
        )
        UPDATE events e
        SET status = 'processing',
            locked_by = :worker_id,
            locked_until = now() + interval '30 seconds',
            attempts = attempts + 1
        FROM picked
        WHERE e.id = picked.id
        RETURNING e.id
        """
    )
    ids = (await db.execute(sql, {"limit": limit, "worker_id": worker_id})).scalars().all()
    if not ids:
        await db.rollback()
        return []
    rows = (
        (
            await db.execute(
                select(Event).where(Event.id.in_(ids)).order_by(Event.received_at, Event.id)
            )
        )
        .scalars()
        .all()
    )
    await db.commit()
    return list(rows)


async def reap_expired_leases(db: AsyncSession) -> int:
    """Release stranded processing leases after worker crash."""
    res = await db.execute(
        text(
            """
            UPDATE events
            SET status = 'received', locked_by = NULL, locked_until = NULL
            WHERE status = 'processing' AND locked_until < now()
            RETURNING id
            """
        )
    )
    count = len(res.fetchall())
    await db.commit()
    return count


def _extract_ordering_key(parsed: dict[str, Any], paths: list[str]) -> str | None:
    for p in paths:
        try:
            ok, val = resolve_path(parsed, p)
        except Exception:
            continue
        if ok and val is not None:
            return str(val)
    return None


async def _has_older_blocking_event(
    db: AsyncSession,
    *,
    source: Source,
    event: Event,
) -> bool:
    if source.ordering_mode == "relaxed":
        return False

    if event.ordering_key is not None:
        q = text(
            """
            SELECT EXISTS (
                SELECT 1 FROM events
                WHERE source_id = :sid
                  AND event_type = :etype
                  AND ordering_key IS NOT DISTINCT FROM :okey
                  AND status IN ('quarantined', 'held')
                  AND received_at < :rat
            )
            """
        )
        return bool(
            (
                await db.execute(
                    q,
                    {
                        "sid": source.id,
                        "etype": event.event_type,
                        "okey": event.ordering_key,
                        "rat": event.received_at,
                    },
                )
            ).scalar_one()
        )

    if source.unknown_key_policy == "hold_stream":
        q = text(
            """
            SELECT EXISTS (
                SELECT 1 FROM events
                WHERE source_id = :sid
                  AND event_type = :etype
                  AND status IN ('quarantined', 'held')
                  AND received_at < :rat
            )
            """
        )
        return bool(
            (
                await db.execute(
                    q, {"sid": source.id, "etype": event.event_type, "rat": event.received_at}
                )
            ).scalar_one()
        )
    return False


async def process_single_event(
    db: AsyncSession, event_id: UUID, http_client: httpx.AsyncClient
) -> None:
    event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
    if event is None or event.status != "processing":
        return

    source = (await db.execute(select(Source).where(Source.id == event.source_id))).scalar_one()

    # 1. Parse raw bytes with Decimal for money precision
    try:
        parsed = json.loads(event.raw_body.decode("utf-8"), parse_float=Decimal)
        if not isinstance(parsed, dict):
            raise ValueError("Webhook root must be a JSON object")
    except Exception as exc:
        await _quarantine_event(db, event, kind="unparseable", message=f"JSON decode failed: {exc}")
        await db.commit()
        return

    # Persist JSON-safe copy of parsed payload
    event.parsed = json.loads(json.dumps(parsed, default=_json_default))
    if not event.event_type:
        evt_t = (
            parsed.get("type")
            or parsed.get("event_type")
            or parsed.get("event")
            or parsed.get("topic")
        )
        event.event_type = str(evt_t) if isinstance(evt_t, str) else "unknown"

    if event.ordering_key is None and source.ordering_key_paths:
        event.ordering_key = _extract_ordering_key(parsed, list(source.ordering_key_paths))

    # 2. Check per-key ordering hold
    if await _has_older_blocking_event(db, source=source, event=event):
        event.status = "held"
        event.locked_by = None
        event.locked_until = None
        db.add(
            EventLog(
                id=uuid7(),
                event_id=event.id,
                kind="held",
                detail={"ordering_key": event.ordering_key},
            )
        )
        await _notify_event(db, event, "held")
        await db.commit()
        return

    # 3. Resolve adapter & active version
    adapter_row = (
        await db.execute(
            select(Adapter, AdapterVersion, CanonicalType)
            .join(AdapterVersion, AdapterVersion.id == Adapter.active_version_id)
            .join(CanonicalType, CanonicalType.id == Adapter.canonical_type_id)
            .where(Adapter.source_id == source.id, Adapter.event_type == event.event_type)
        )
    ).first()

    if adapter_row is None:
        await _quarantine_event(
            db,
            event,
            kind="unmapped",
            message=f"No active adapter for event_type={event.event_type!r}",
        )
        await db.commit()
        return

    _adapter, adapter_ver, canonical_type = adapter_row
    event.adapter_version_id = adapter_ver.id

    # 4. Contract + Map via pure DSL interpreter
    dsl_res = evaluate_mapping(adapter_ver.mapping, parsed)
    if not dsl_res.ok or dsl_res.value is None:
        leaf_types = flatten_leaf_types(event.parsed)
        await _quarantine_event(
            db,
            event,
            kind="structural",
            message=dsl_res.error or "Contract mapping failed",
            extra={
                "failed_field": dsl_res.field,
                "observed_leaves": {k: v[0] for k, v in leaf_types.items()},
            },
        )
        await db.commit()
        return

    # 5. Canonical Gate (Pydantic + Safe Invariants)
    model_cls = CANONICAL_MODELS.get(canonical_type.name)
    if model_cls is not None:
        try:
            validated = model_cls.model_validate(dsl_res.value)
            canonical_obj = json.loads(validated.model_dump_json())
        except ValidationError as exc:
            await _quarantine_event(
                db,
                event,
                kind="canonical",
                message=f"Canonical validation failed: {exc.errors()}",
            )
            await db.commit()
            return
    else:
        canonical_obj = json.loads(json.dumps(dsl_res.value, default=_json_default))

    inv_ok, inv_err = evaluate_invariants(
        list(canonical_type.invariants or []),
        canonical=canonical_obj,
        raw_payload=parsed,
        received_at=event.received_at,
    )
    if not inv_ok:
        await _quarantine_event(
            db,
            event,
            kind="semantic",
            message=inv_err or "Invariant violated",
        )
        await db.commit()
        return

    event.canonical = canonical_obj

    # 6. Deliver signed + provenance-stamped payload to downstream consumer
    if not _breaker_allows(source.id):
        delay = compute_backoff_seconds(event.attempts)
        event.status = "received"
        event.locked_by = None
        event.locked_until = None
        event.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)
        db.add(
            EventLog(
                id=uuid7(),
                event_id=event.id,
                kind="circuit_open_backoff",
                detail={"delay_s": delay},
            )
        )
        await db.commit()
        return

    try:
        expected_demo_dest = f"{settings.consumer_demo_url.rstrip('/')}/events"
        expected_sink_prefix = (
            f"{settings.driftgate_ingest_base.rstrip('/')}/api/sources/sink/"
        )
        is_local_demo_target = (
            source.destination_url == expected_demo_dest
            or source.destination_url.startswith(expected_sink_prefix)
        )
        extra_allow = (
            {"consumer-demo", "vendor-sim", "127.0.0.1", "localhost"}
            if settings.demo_mode and is_local_demo_target
            else None
        )
        validate_outbound_url(
            source.destination_url, demo_mode=settings.demo_mode, allowlist_hosts=extra_allow
        )
    except SSRFError as exc:
        event.status = "dead"
        event.locked_by = None
        event.locked_until = None
        event.error = {"kind": "ssrf_blocked", "message": str(exc)}
        await _notify_event(db, event, "dead")
        await db.commit()
        return

    out_bytes = json.dumps(canonical_obj, separators=(",", ":")).encode("utf-8")
    ds_secret = decrypt_secret(source.downstream_signing_secret_enc, settings.secret_key)
    sig_header = build_signature_header(ds_secret, out_bytes)
    is_healed = adapter_ver.origin != "human" or adapter_ver.version_no > 1
    is_replay = event.heal_case_id is not None

    headers = {
        "Content-Type": "application/json",
        "X-DriftGate-Signature": sig_header,
        "X-DriftGate-Workspace-Id": str(event.workspace_id),
        "X-DriftGate-Event-Id": str(event.id),
        "Idempotency-Key": str(event.id),
        "X-DriftGate-Healed": "true" if is_healed else "false",
        "X-DriftGate-Adapter-Version": f"v{adapter_ver.version_no}",
        "X-DriftGate-Replay": "true" if is_replay else "false",
    }

    try:
        resp = await http_client.post(
            source.destination_url,
            content=out_bytes,
            headers=headers,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        await _handle_transient_failure(db, event, source, reason=f"HTTP error: {exc}")
        await db.commit()
        return

    if 200 <= resp.status_code < 300:
        _record_breaker_success(source.id)
        event.status = "delivered"
        event.delivered_at = datetime.now(UTC)
        event.locked_by = None
        event.locked_until = None
        event.error = None
        db.add(
            EventLog(
                id=uuid7(),
                event_id=event.id,
                kind="delivered",
                detail={"http_status": resp.status_code, "adapter_version": adapter_ver.version_no},
            )
        )
        if not is_healed:
            await _record_golden_and_profiles(
                db,
                adapter_id=_adapter.id,
                raw_parsed=event.parsed,
                canonical=canonical_obj,
                shape_fp=adapter_ver.mapping_hash,
            )
        await _update_drain_progress(db, event)
        await _record_canary_outcome(db, adapter_ver=adapter_ver, is_non_transient_failure=False)
        await _notify_event(db, event, "delivered")
        await db.commit()
        return

    if is_transient_status(resp.status_code):
        await _handle_transient_failure(
            db,
            event,
            source,
            reason=f"HTTP {resp.status_code}",
            retry_after=resp.headers.get("Retry-After"),
        )
        await db.commit()
        return

    if resp.status_code == 422:
        await _quarantine_event(
            db,
            event,
            kind="consumer_rejected",
            message=f"Consumer 422: {resp.text[:500]}",
            extra={"http_status": 422},
        )
        await _record_canary_outcome(db, adapter_ver=adapter_ver, is_non_transient_failure=True)
        await db.commit()
        return

    # Other 4xx = consumer or configuration error (dead, not vendor drift)
    event.status = "dead"
    event.locked_by = None
    event.locked_until = None
    event.error = {
        "kind": "consumer_4xx",
        "http_status": resp.status_code,
        "message": resp.text[:500],
    }
    db.add(EventLog(id=uuid7(), event_id=event.id, kind="dead", detail=event.error))
    await _record_canary_outcome(db, adapter_ver=adapter_ver, is_non_transient_failure=True)
    await _notify_event(db, event, "dead")
    await db.commit()


async def _handle_transient_failure(
    db: AsyncSession,
    event: Event,
    source: Source,
    *,
    reason: str,
    retry_after: str | None = None,
) -> None:
    _record_breaker_failure(source.id)
    if event.attempts >= MAX_DELIVERY_ATTEMPTS:
        event.status = "dead"
        event.locked_by = None
        event.locked_until = None
        event.error = {"kind": "transient_exhausted", "message": reason}
        db.add(EventLog(id=uuid7(), event_id=event.id, kind="dead", detail=event.error))
        await _notify_event(db, event, "dead")
        return

    delay = compute_backoff_seconds(event.attempts, retry_after=retry_after)
    event.status = "received"
    event.locked_by = None
    event.locked_until = None
    event.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)
    event.error = {"kind": "transient", "message": reason, "next_delay_s": delay}
    db.add(EventLog(id=uuid7(), event_id=event.id, kind="retry_scheduled", detail=event.error))
    await _notify_event(db, event, "retry_scheduled")
