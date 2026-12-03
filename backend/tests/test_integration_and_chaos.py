"""PostgreSQL integration & chaos tests (run in CI / Docker Postgres when TEST_DATABASE_URL set)."""

import asyncio
import json
import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from driftgate.adapters.pg.models import (
    Adapter,
    AdapterVersion,
    CanonicalType,
    Event,
    HealCase,
    Source,
    Workspace,
)
from driftgate.adapters.pg.secrets import encrypt_secret
from driftgate.config import settings
from driftgate.domain.ids import uuid7
from driftgate.domain.models import PaymentSucceeded
from driftgate.services.heal_engine import advance_heal_case, approve_heal_case
from driftgate.services.pipeline import claim_event_batch, reap_expired_leases

TEST_DB_URL = os.getenv("TEST_DATABASE_URL")


@pytest.mark.skipif(not TEST_DB_URL, reason="TEST_DATABASE_URL not set (runs against Postgres)")
@pytest.mark.asyncio
async def test_postgres_stampede_single_flight_and_reaper() -> None:
    engine = create_async_engine(TEST_DB_URL, pool_pre_ping=True)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    ws_id = uuid7()
    src_id = uuid7()
    ctype_id = uuid7()
    ad_id = uuid7()
    ver_id = uuid7()

    async with session_maker() as db:
        ws = Workspace(id=ws_id, demo=True, autonomy_level="L1")
        src = Source(
            id=src_id,
            workspace_id=ws_id,
            name="payflow_test",
            signing_secret_enc=encrypt_secret("sec", settings.secret_key),
            downstream_signing_secret_enc=encrypt_secret("ds_sec", settings.secret_key),
            destination_url="http://consumer-demo:8002/events",
            ordering_mode="per_key",
            ordering_key_paths=["$.data.charge_id"],
        )
        ctype = CanonicalType(
            id=ctype_id,
            workspace_id=ws_id,
            name="payment.succeeded",
            version=1,
            json_schema=PaymentSucceeded.model_json_schema(),
            invariants=[],
        )
        mapping = {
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
                    "transforms": [
                        {"op": "parse_datetime", "formats": ["epoch_s"]},
                        {"op": "to_iso"},
                    ],
                },
            },
        }
        ver = AdapterVersion(
            id=ver_id,
            adapter_id=ad_id,
            version_no=1,
            mapping=mapping,
            mapping_hash="h1",
            input_contract={},
            status="active",
            origin="human",
        )
        ad = Adapter(
            id=ad_id,
            workspace_id=ws_id,
            source_id=src_id,
            event_type="payment.succeeded",
            canonical_type_id=ctype_id,
            active_version_id=None,
        )
        db.add(ws)
        await db.flush()
        db.add_all([src, ctype])
        await db.flush()
        db.add(ad)
        await db.flush()
        db.add(ver)
        await db.flush()
        ad.active_version_id = ver_id

        # Insert 10 drifted events simultaneously
        now_ts = int(time.time())
        for i in range(10):
            payload = {
                "id": f"evt_st_{i}",
                "type": "payment.succeeded",
                "created": now_ts,
                "data": {
                    "charge": {"id": f"ch_st_{i}"},
                    "amount_total": 2500,
                    "currency": "USD",
                    "customer": {"id": f"cus_st_{i}"},
                    "status": "succeeded",
                },
            }
            raw = json.dumps(payload).encode("utf-8")
            db.add(
                Event(
                    id=uuid7(),
                    workspace_id=ws_id,
                    source_id=src_id,
                    external_id=payload["id"],
                    dedup_key=payload["id"],
                    event_type="payment.succeeded",
                    raw_body=raw,
                    body_sha256="sha",
                    parsed=payload,
                    status="quarantined",
                )
            )
        await db.commit()

    # Run concurrent claim/reap check + single-flight heal case check across isolated sessions
    from driftgate.services.detector import sentinel_evaluate_and_open

    async with session_maker() as db:
        ev_ids = (
            (await db.execute(select(Event.id).where(Event.workspace_id == ws_id))).scalars().all()
        )

    async def _eval_one(eid):
        async with session_maker() as sdb:
            ev = (await sdb.execute(select(Event).where(Event.id == eid))).scalar_one()
            await sentinel_evaluate_and_open(sdb, ev)
            await sdb.commit()

    await asyncio.gather(*(_eval_one(eid) for eid in ev_ids[:5]))

    async with session_maker() as db:
        cases = (
            (await db.execute(select(HealCase).where(HealCase.workspace_id == ws_id)))
            .scalars()
            .all()
        )
        assert len(cases) == 1  # Single-flight invariant enforced!
        case_id = cases[0].id

        # Bypass debounce for deterministic test
        await db.execute(
            text(
                "UPDATE heal_cases SET debounce_until = now() - interval '1 second' WHERE id = :id"
            ),
            {"id": case_id},
        )
        await db.commit()
        db.expire_all()

        for _ in range(4):
            await advance_heal_case(db, case_id)

        hc = (await db.execute(select(HealCase).where(HealCase.id == case_id))).scalar_one()
        assert hc.state == "AWAITING_APPROVAL"
        assert hc.resolver_path == "heuristic"

        res = await approve_heal_case(db, case_id=case_id)
        assert res["drain_total"] == 10

        # Simulate crashed worker lease expiry -> reaper releases it
        batch = await claim_event_batch(db, worker_id="crashed-w", limit=3)
        assert len(batch) == 3
        await db.execute(
            text("UPDATE events SET locked_until = :past WHERE locked_by = 'crashed-w'"),
            {"past": datetime.now(UTC) - timedelta(seconds=60)},
        )
        await db.commit()
        reaped = await reap_expired_leases(db)
        assert reaped == 3

        await db.execute(text("DELETE FROM workspaces WHERE id = :id"), {"id": ws_id})
        await db.commit()
    await engine.dispose()
