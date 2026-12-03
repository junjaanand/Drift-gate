from datetime import UTC, datetime

from driftgate.domain.codegen import render_python_adapter, render_replay_report_md
from driftgate.domain.docs import (
    check_docs_agreement,
    extract_declared_changes_heuristic,
    rank_changelog_chunks,
)
from driftgate.domain.models import PaymentSucceeded
from driftgate.domain.verify import verify_candidate_mapping


def test_codegen_and_v11_equivalence_and_m9_divergence() -> None:
    now = datetime.now(UTC)
    now_ts = int(now.timestamp())
    mapping = {
        "dsl": "driftgate.map/1",
        "fields": {
            "id": {"from": ["$.id"]},
            "charge_id": {"from": ["$.data.charge_id", "$.data.charge.id"]},
            "amount_cents": {"from": ["$.data.amount", "$.data.amount_total"]},
            "currency": {"from": ["$.data.currency"]},
            "customer_id": {"from": ["$.data.customer_id", "$.data.customer.id"]},
            "status": {"from": ["$.data.status"]},
            "occurred_at": {
                "from": ["$.created"],
                "transforms": [{"op": "parse_datetime", "formats": ["epoch_s"]}, {"op": "to_iso"}],
            },
        },
    }
    payloads = [
        {
            "id": "evt_v11_1",
            "created": now_ts - 5,
            "data": {
                "charge": {"id": "ch_1"},
                "amount_total": 3500,
                "currency": "USD",
                "customer": {"id": "cus_1"},
                "status": "succeeded",
            },
        }
    ]
    code, test_code = render_python_adapter(
        mapping=mapping, event_type="payment.succeeded", version_no=2
    )
    assert "def adapt_payment_succeeded" in code
    assert "test_payment_succeeded_v2_fixtures" in test_code

    rep_pass = verify_candidate_mapping(
        mapping=mapping,
        case_payloads=payloads,
        golden_samples=[],
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        rendered_code=code,
        rendered_fn_name="adapt_payment_succeeded",
    )
    v11_pass = next(c for c in rep_pass["checks"] if c["id"] == "V11")
    assert v11_pass["result"] == "pass"
    assert rep_pass["hard_passed"] is True

    # M9: Divergent rendered code must fail V11
    rep_fail = verify_candidate_mapping(
        mapping=mapping,
        case_payloads=payloads,
        golden_samples=[],
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        rendered_code="def adapt_payment_succeeded(p):\n    return {'id': 'diverged'}\n",
        rendered_fn_name="adapt_payment_succeeded",
    )
    v11_fail = next(c for c in rep_fail["checks"] if c["id"] == "V11")
    assert v11_fail["result"] == "fail"
    assert rep_fail["hard_passed"] is False

    md = render_replay_report_md(
        case_id="hc_12345678",
        event_type="payment.succeeded",
        version_no=2,
        origin="heuristic",
        verification=rep_pass,
    )
    assert "DriftGate Replay Proof" in md
    assert "V11" in md


def test_doc_analyst_bm25_and_undocumented_mismatch() -> None:
    changelog = (
        "2026-12-01: payment.succeeded status 'succeeded' is now emitted as 'paid'; "
        "charge_id and customer_id nested under charge.id and customer.id."
    )
    ranked = rank_changelog_chunks(changelog, query_tokens=["status", "succeeded"])
    changes = extract_declared_changes_heuristic(ranked)
    assert any(c["from"] == "succeeded" and c["to"] == "paid" for c in changes)

    agrees, mismatch = check_docs_agreement(
        diff_report={
            "missing_fields": [{"field": "status", "expected_paths": ["$.data.status"]}],
            "added_paths": [],
        },
        declared_changes=changes,
    )
    assert agrees and not mismatch

    # Undocumented drift raises mismatch flag
    agrees2, mismatch2 = check_docs_agreement(
        diff_report={
            "missing_fields": [{"field": "amount_cents", "expected_paths": ["$.data.amount"]}],
            "added_paths": [],
        },
        declared_changes=[],
    )
    assert not agrees2 and mismatch2
