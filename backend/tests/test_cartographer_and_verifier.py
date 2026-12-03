from datetime import UTC, datetime

from driftgate.domain.diffing import compute_structural_diff, update_profile_stats
from driftgate.domain.matching import match_drifted_fields
from driftgate.domain.models import PaymentSucceeded
from driftgate.domain.risk import compute_risk_tier
from driftgate.domain.verify import run_mapping_in_sandbox, verify_candidate_mapping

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


def _golden_v1_corpus(now_ts: int) -> list[dict]:
    samples = []
    for i in range(4):
        raw = {
            "id": f"evt_v1_{i}",
            "type": "payment.succeeded",
            "created": now_ts - 30 - i,
            "data": {
                "charge_id": f"ch_v1_{i}",
                "amount": 2500 + i * 500,
                "currency": "USD",
                "customer_id": f"cus_v1_{i}",
                "status": "succeeded",
                "line_items": [{"unit_cents": 2500 + i * 500, "qty": 1}],
            },
        }
        dt_iso = datetime.fromtimestamp(raw["created"], tz=UTC).isoformat().replace("+00:00", "Z")
        expected = {
            "id": raw["id"],
            "charge_id": raw["data"]["charge_id"],
            "amount_cents": raw["data"]["amount"],
            "currency": "USD",
            "customer_id": raw["data"]["customer_id"],
            "status": "succeeded",
            "occurred_at": dt_iso,
        }
        samples.append({"raw": raw, "expected_canonical": expected})
    return samples


def _build_profiles(golden: list[dict]) -> dict[str, dict]:
    profiles: dict[str, dict] = {}
    for g in golden:
        for k, v in g["expected_canonical"].items():
            profiles[k] = update_profile_stats(profiles.get(k), [v])
    return profiles


def test_s1_rename_and_nest_heals_end_to_end_without_llm() -> None:
    now_ts = int(datetime.now(UTC).timestamp())
    golden = _golden_v1_corpus(now_ts)
    profiles = _build_profiles(golden)

    drifted_batch_a = [
        {
            "id": f"evt_v2_{i}",
            "type": "payment.succeeded",
            "created": now_ts - 10 - i,
            "data": {
                "charge": {"id": f"ch_v2_{i}"},
                "amount_total": 3000 + i * 200,
                "currency": "USD",
                "customer": {"id": f"cus_v2_{i}"},
                "status": "succeeded",
                "line_items": [{"unit_cents": 3000 + i * 200, "qty": 1}],
            },
        }
        for i in range(3)
    ]
    drifted_batch_b = [
        {**p, "id": f"{p['id']}_x", "data": {**p["data"], "amount_total": 9999}}
        for p in drifted_batch_a
    ]

    diff_a = compute_structural_diff(BASELINE_MAPPING, drifted_batch_a)
    diff_b = compute_structural_diff(BASELINE_MAPPING, drifted_batch_b)
    # Value-erased fingerprint stays identical across different event values
    assert diff_a["fingerprint"] == diff_b["fingerprint"]
    assert len(diff_a["missing_fields"]) == 3

    carto = match_drifted_fields(
        active_mapping=BASELINE_MAPPING,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        payloads=drifted_batch_a,
        diff_report=diff_a,
        profiles=profiles,
        ordering_key_paths=["$.data.charge_id"],
    )
    assert carto.resolved_all
    assert "$.data.amount_total" in carto.proposed_mapping["fields"]["amount_cents"]["from"]
    assert "$.data.customer.id" in carto.proposed_mapping["fields"]["customer_id"]["from"]
    assert "$.data.charge.id" in carto.proposed_mapping["fields"]["charge_id"]["from"]
    assert "$.data.charge.id" in carto.provisional_ordering_paths

    invariants = [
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
    ]
    report = verify_candidate_mapping(
        mapping=carto.proposed_mapping,
        case_payloads=drifted_batch_a,
        golden_samples=golden,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        invariants=invariants,
        profiles=profiles,
    )
    assert report["hard_passed"] is True
    assert report["coverage"] == {"payloads": 3, "mapped_ok": 3}

    tier, _reasons = compute_risk_tier(
        mapping=carto.proposed_mapping,
        origin="heuristic",
        verification=report,
        parent_mapping=BASELINE_MAPPING,
    )
    assert tier == "R1"


def test_s5_timestamp_epoch_to_iso_heals_without_llm() -> None:
    now = datetime.now(UTC)
    now_ts = int(now.timestamp())
    golden = _golden_v1_corpus(now_ts)
    profiles = _build_profiles(golden)

    s5_payloads = [
        {
            "id": f"evt_iso_{i}",
            "type": "payment.succeeded",
            "created_at": now.isoformat().replace("+00:00", "Z"),
            "data": {
                "charge_id": f"ch_iso_{i}",
                "amount": 2500,
                "currency": "USD",
                "customer_id": f"cus_iso_{i}",
                "status": "succeeded",
            },
        }
        for i in range(2)
    ]
    diff = compute_structural_diff(BASELINE_MAPPING, s5_payloads)
    carto = match_drifted_fields(
        active_mapping=BASELINE_MAPPING,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        payloads=s5_payloads,
        diff_report=diff,
        profiles=profiles,
    )
    assert carto.resolved_all
    report = verify_candidate_mapping(
        mapping=carto.proposed_mapping,
        case_payloads=s5_payloads,
        golden_samples=golden,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        profiles=profiles,
    )
    assert report["hard_passed"] is True


def test_verifier_mutation_suite_m1_to_m7() -> None:
    now_ts = int(datetime.now(UTC).timestamp())
    golden = _golden_v1_corpus(now_ts)
    profiles = _build_profiles(golden)
    invariants = [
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
    ]
    payloads = [
        {
            "id": f"evt_m_{i}",
            "type": "payment.succeeded",
            "created": now_ts - 20 - i,
            "data": {
                "charge": {"id": f"ch_m_{i}"},
                "amount_total": 4000,
                "currency": "USD",
                "customer": {"id": f"cus_m_{i}"},
                "status": "succeeded",
                "line_items": [{"unit_cents": 2000, "qty": 2}],
            },
        }
        for i in range(3)
    ]
    good_s1 = {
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

    def checks_map(rep: dict) -> dict[str, dict]:
        return {c["id"]: c for c in rep["checks"]}

    # M1: Required field sourced from literal default
    m1 = {
        "dsl": "driftgate.map/1",
        "fields": {
            **good_s1["fields"],
            "currency": {
                "from": ["$.nonexistent"],
                "transforms": [{"op": "default", "value": "USD"}],
            },
        },
    }
    r1 = verify_candidate_mapping(
        mapping=m1,
        case_payloads=payloads,
        golden_samples=golden,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        invariants=invariants,
        profiles=profiles,
    )
    assert not r1["hard_passed"]

    # M2: Path pointing at wrong sibling -> caught by V4 / V6
    m2 = {
        "dsl": "driftgate.map/1",
        "fields": {**good_s1["fields"], "customer_id": {"from": ["$.data.charge.id"]}},
    }
    r2 = verify_candidate_mapping(
        mapping=m2,
        case_payloads=payloads,
        golden_samples=golden,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        invariants=invariants,
        profiles=profiles,
    )
    assert not r2["hard_passed"]
    assert checks_map(r2)["V6"]["result"] == "fail" or checks_map(r2)["V4"]["result"] == "fail"

    # M3: Wrong unit multiplier (div by 100) -> caught by V3 & V7
    m3 = {
        "dsl": "driftgate.map/1",
        "fields": {
            **good_s1["fields"],
            "amount_cents": {
                "from": ["$.data.amount_total"],
                "transforms": [{"op": "div", "k": 100}],
            },
        },
    }
    r3 = verify_candidate_mapping(
        mapping=m3,
        case_payloads=payloads,
        golden_samples=golden,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        invariants=invariants,
        profiles=profiles,
    )
    assert not r3["hard_passed"]
    assert checks_map(r3)["V3"]["result"] == "fail"
    assert checks_map(r3)["V7"]["result"] == "warn"

    # M4: Drops old-format fallback candidate -> caught by V4 golden corpus
    m4 = {
        "dsl": "driftgate.map/1",
        "fields": {**good_s1["fields"], "amount_cents": {"from": ["$.data.amount_total"]}},
    }
    r4 = verify_candidate_mapping(
        mapping=m4,
        case_payloads=payloads,
        golden_samples=golden,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        invariants=invariants,
        profiles=profiles,
    )
    assert not r4["hard_passed"]
    assert checks_map(r4)["V4"]["result"] == "fail"

    # M5: Two canonical fields mapped to one source path -> caught by V6
    m5 = {
        "dsl": "driftgate.map/1",
        "fields": {
            **good_s1["fields"],
            "charge_id": {"from": ["$.data.customer.id"]},
            "customer_id": {"from": ["$.data.customer.id"]},
        },
    }
    r5 = verify_candidate_mapping(
        mapping=m5,
        case_payloads=payloads,
        golden_samples=golden,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        invariants=invariants,
        profiles=profiles,
    )
    assert not r5["hard_passed"]
    assert checks_map(r5)["V6"]["result"] == "fail"

    # M6: Timestamp parsed with wrong epoch scale -> caught by V3 temporal sanity
    payloads_ms = [{**p, "created": now_ts} for p in payloads]
    # Even if forced into 1970 via div(1000), temporal_window fails closed
    m6_forced = {
        "dsl": "driftgate.map/1",
        "fields": {
            **good_s1["fields"],
            "occurred_at": {
                "from": ["$.created"],
                "transforms": [
                    {"op": "div", "k": 1000},
                    {"op": "parse_datetime", "formats": ["epoch_s"]},
                    {"op": "to_iso"},
                ],
            },
        },
    }
    r6 = verify_candidate_mapping(
        mapping=m6_forced,
        case_payloads=payloads_ms,
        golden_samples=golden,
        canonical_schema=PaymentSucceeded.model_json_schema(),
        canonical_model=PaymentSucceeded,
        invariants=invariants,
        profiles=profiles,
    )
    assert not r6["hard_passed"]
    assert checks_map(r6)["V3"]["result"] == "fail"

    # M7: Sandbox timeout / kill protection
    ok_sbx, _res, _w, err_sbx = run_mapping_in_sandbox(
        mapping=good_s1, payloads=payloads, timeout_s=0.001
    )
    assert not ok_sbx and "timeout" in (err_sbx or "").lower()
