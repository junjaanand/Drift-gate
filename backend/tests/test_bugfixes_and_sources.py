"""Regression tests for Tasks 1-6, 11 & 13 bug fixes and custom webhook sources."""

import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from driftgate.adapters.llm import LLMUnavailableError
from driftgate.adapters.pg.models import (
    Adapter,
    AdapterVersion,
    CanonicalType,
    HealCase,
    LLMCall,
    Outbox,
    Source,
    Workspace,
)
from driftgate.adapters.pg.secrets import encrypt_secret
from driftgate.config import settings
from driftgate.domain.author import validate_and_merge_author_patch
from driftgate.domain.diffing import compute_structural_diff
from driftgate.domain.ids import uuid7
from driftgate.domain.models import PaymentSucceeded
from driftgate.services.heal_engine import (
    advance_heal_case,
    approve_heal_case,
    rollback_heal_case,
)

BASELINE_MAPPING = {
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


def test_author_rejects_enum_map_wrong_key_and_missing_scale_k() -> None:
    with pytest.raises(ValueError, match="requires non-empty dict parameter 'map'"):
        validate_and_merge_author_patch(
            patch_obj={
                "fields": [
                    {
                        "field": "status",
                        "from": ["$.data.status"],
                        "transforms": [{"op": "enum_map", "mapping": {"paid": "succeeded"}}],
                        "rationale": "Wrong key mapping instead of map",
                        "confidence": 0.9,
                    }
                ]
            },
            base_mapping=BASELINE_MAPPING,
            allowed_paths=["$.data.status"],
            canonical_fields=list(BASELINE_MAPPING["fields"].keys()),
        )

    with pytest.raises(ValueError, match="requires integer parameter 'k'"):
        validate_and_merge_author_patch(
            patch_obj={
                "fields": [
                    {
                        "field": "amount_cents",
                        "from": ["$.data.amount"],
                        "transforms": [{"op": "mul"}],
                        "rationale": "Missing k",
                        "confidence": 0.8,
                    }
                ]
            },
            base_mapping=BASELINE_MAPPING,
            allowed_paths=["$.data.amount"],
            canonical_fields=list(BASELINE_MAPPING["fields"].keys()),
        )


def test_generic_structural_diff_detects_arbitrary_schema_type_drift() -> None:
    custom_schema = {
        "type": "object",
        "required": ["id", "pr_number", "is_draft", "state"],
        "properties": {
            "id": {"type": "string"},
            "pr_number": {"type": "integer"},
            "is_draft": {"type": "boolean"},
            "state": {"type": "string", "enum": ["open", "closed"]},
        },
    }
    custom_mapping = {
        "dsl": "driftgate.map/1",
        "fields": {
            "id": {"from": ["$.id"]},
            "pr_number": {"from": ["$.pr.number"]},
            "is_draft": {"from": ["$.pr.draft"]},
            "state": {"from": ["$.pr.state"]},
        },
    }
    payload = {
        "id": "gh_1",
        "pr": {"number": "42", "draft": "no", "state": "opened"},
    }
    diff = compute_structural_diff(custom_mapping, [payload], canonical_schema=custom_schema)
    changed_fields = {tc["field"]: tc["observed_type"] for tc in diff["type_changed"]}
    assert changed_fields["pr_number"] == "str"
    assert changed_fields["is_draft"] == "str"
    assert changed_fields["state"] == "enum:'opened'"


TEST_DB_URL = os.getenv("TEST_DATABASE_URL")


class _FailingLLM:
    provider = "groq"
    primary_model = "bad/model"
    fallback_model = ""

    async def generate_structured(self, **_kwargs):
        raise LLMUnavailableError("HTTP 404 for model='bad/model': model not found")


@pytest.mark.skipif(not TEST_DB_URL, reason="TEST_DATABASE_URL not set")
@pytest.mark.asyncio
async def test_failed_llm_persisted_and_rollback_does_not_reheal() -> None:
    engine = create_async_engine(TEST_DB_URL, pool_pre_ping=True)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    ws_id = uuid7()
    src_id = uuid7()
    ctype_id = uuid7()
    ad_id = uuid7()
    v1_id = uuid7()

    async with session_maker() as db:
        ws = Workspace(id=ws_id, demo=True, autonomy_level="L1")
        src = Source(
            id=src_id,
            workspace_id=ws_id,
            name="custom_stripe",
            signing_secret_enc=encrypt_secret("sec", settings.secret_key),
            downstream_signing_secret_enc=encrypt_secret("ds", settings.secret_key),
            destination_url="http://127.0.0.1:8002/events",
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
        v1 = AdapterVersion(
            id=v1_id,
            adapter_id=ad_id,
            version_no=1,
            mapping=BASELINE_MAPPING,
            mapping_hash="h1",
            input_contract={"required": ["$.id"]},
            status="active",
            origin="human",
            risk_tier="R0",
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
        db.add(v1)
        await db.flush()
        ad.active_version_id = v1_id

        # Seed a failing LLM case (S2) and confirm failed LLMCall row is saved
        from driftgate.adapters.pg.models import Event

        hc_id = uuid7()
        now = datetime.now(UTC)
        hc = HealCase(
            id=hc_id,
            workspace_id=ws_id,
            source_id=src_id,
            event_type="payment.succeeded",
            state="OPENED",
            debounce_until=now,
        )
        ev = Event(
            id=uuid7(),
            workspace_id=ws_id,
            source_id=src_id,
            dedup_key="evt_fail_1",
            event_type="payment.succeeded",
            raw_body=b"{}",
            body_sha256="sha",
            parsed={
                "id": "evt_fail_1",
                "type": "payment.succeeded",
                "created": int(now.timestamp()),
                "data": {
                    "charge_id": "ch_1",
                    "amount": "12.50",
                    "currency": "USD",
                    "customer_id": "cus_1",
                    "status": "succeeded",
                },
            },
            status="quarantined",
            heal_case_id=hc_id,
        )
        db.add_all([hc, ev])
        await db.commit()

        await advance_heal_case(db, hc_id, llm_client=_FailingLLM())  # OPENED -> ANALYZING
        await advance_heal_case(db, hc_id, llm_client=_FailingLLM())  # ANALYZING -> PROPOSING
        await advance_heal_case(db, hc_id, llm_client=_FailingLLM())  # PROPOSING -> ESCALATED

        llm_rows = (
            await db.execute(select(LLMCall).where(LLMCall.heal_case_id == hc_id))
        ).scalars().all()
        assert len(llm_rows) == 1
        assert llm_rows[0].ok is False
        assert "404" in (llm_rows[0].error or "")

        # Now test approval outbox uses source.name and rollback enters ESCALATED (no loop)
        v2_id = uuid7()
        v2 = AdapterVersion(
            id=v2_id,
            adapter_id=ad_id,
            parent_id=v1_id,
            version_no=2,
            mapping=BASELINE_MAPPING,
            mapping_hash="h2",
            input_contract={"required": ["$.id"]},
            status="verified",
            origin="heuristic",
            risk_tier="R1",
            verification={
                "hard_passed": True,
                "coverage": {"payloads": 1, "mapped_ok": 1},
                "checks": [],
            },
            rendered_code="# code",
            rendered_tests="# test",
        )
        db.add(v2)
        await db.flush()
        hc.state = "AWAITING_APPROVAL"
        hc.candidate_version_id = v2_id
        await db.commit()

        await approve_heal_case(db, case_id=hc_id, actor="tester")
        ob = (
            await db.execute(select(Outbox).where(Outbox.workspace_id == ws_id))
        ).scalar_one()
        assert "adapters/custom_stripe/payment.succeeded.mapping.json" in ob.payload["files"]

        rb = await rollback_heal_case(db, case_id=hc_id, actor="tester")
        assert rb["status"] == "rolled_back"
        hc_after = (await db.execute(select(HealCase).where(HealCase.id == hc_id))).scalar_one()
        assert hc_after.state == "ESCALATED"

    await engine.dispose()
