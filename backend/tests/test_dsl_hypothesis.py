import random
from datetime import UTC, datetime, timedelta
from typing import Any

from driftgate.domain.dsl import (
    derive_input_contract,
    evaluate_invariants,
    evaluate_mapping,
    flatten_leaf_types,
)


def _rand_json(rng: random.Random, depth: int = 0) -> Any:
    if depth >= 4:
        return rng.choice([None, True, False, 0, -42, 3.14, "abc", "12.50", "2026-12-01T00:00:00Z"])
    kind = rng.randint(0, 6)
    if kind == 0:
        return None
    if kind == 1:
        return rng.choice([True, False])
    if kind == 2:
        return rng.randint(-10_000, 10_000)
    if kind == 3:
        return rng.uniform(-1000.0, 1000.0)
    if kind == 4:
        return "".join(rng.choices("abcdef0123456789.-:T Z", k=rng.randint(0, 20)))
    if kind == 5:
        return [_rand_json(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    return {f"k{rng.randint(0, 6)}": _rand_json(rng, depth + 1) for _ in range(rng.randint(0, 5))}


def test_dsl_totality_and_determinism_fuzz_100_cases() -> None:
    mapping = {
        "dsl": "driftgate.map/1",
        "fields": {
            "id": {"from": ["$.id", "$.k0"]},
            "amount_cents": {
                "from": ["$.data.amount", "$.data.amount_total", "$.k1"],
                "transforms": [{"op": "to_decimal_minor", "scale": 2}],
            },
        },
    }
    rng = random.Random(20261203)
    for _ in range(100):
        payload = _rand_json(rng)
        res1 = evaluate_mapping(mapping, payload)
        res2 = evaluate_mapping(mapping, payload)
        assert res1 == res2


try:
    from hypothesis import given
    from hypothesis import settings as h_settings
    from hypothesis import strategies as st

    JSON_SCALARS = st.one_of(
        st.none(),
        st.booleans(),
        st.integers(-1_000_000, 1_000_000),
        st.floats(allow_nan=False, allow_infinity=False, width=32),
        st.text(max_size=40),
    )
    JSON_VALUES: st.SearchStrategy[Any] = st.recursive(
        JSON_SCALARS,
        lambda children: st.one_of(
            st.lists(children, max_size=5),
            st.dictionaries(st.text(min_size=1, max_size=12), children, max_size=6),
        ),
        max_leaves=20,
    )

    @h_settings(max_examples=75, deadline=None)
    @given(payload=JSON_VALUES)
    def test_dsl_hypothesis_property(payload: Any) -> None:
        mapping = {
            "dsl": "driftgate.map/1",
            "fields": {
                "id": {"from": ["$.id"]},
                "amount_cents": {
                    "from": ["$.data.amount", "$.data.amount_total"],
                    "transforms": [{"op": "to_decimal_minor", "scale": 2}],
                },
            },
        }
        assert evaluate_mapping(mapping, payload) == evaluate_mapping(mapping, payload)
except ImportError:
    pass


def test_additive_mapping_handles_v1_and_v2_coexistence() -> None:
    mapping = {
        "dsl": "driftgate.map/1",
        "fields": {
            "id": {"from": ["$.id"]},
            "amount_cents": {
                "from": ["$.data.amount", "$.data.amount_total"],
                "transforms": [{"op": "to_decimal_minor", "scale": 2}],
            },
            "customer_id": {"from": ["$.data.customer_id", "$.data.customer.id"]},
            "status": {
                "from": ["$.data.status"],
                "transforms": [
                    {"op": "enum_map", "map": {"paid": "succeeded", "succeeded": "succeeded"}}
                ],
            },
            "occurred_at": {
                "from": ["$.created", "$.created_at"],
                "transforms": [
                    {"op": "parse_datetime", "formats": ["epoch_s", "iso8601"]},
                    {"op": "to_iso"},
                ],
            },
        },
    }

    v1_exact = {
        "id": "evt_1",
        "created": 1700000000,
        "data": {"amount": "12.50", "customer_id": "cus_1", "status": "succeeded"},
    }
    v2 = {
        "id": "evt_2",
        "created_at": "2026-12-01T00:00:00Z",
        "data": {"amount_total": "12.50", "customer": {"id": "cus_2"}, "status": "paid"},
    }

    r1 = evaluate_mapping(mapping, v1_exact)
    r2 = evaluate_mapping(mapping, v2)
    assert r1.ok and r1.value is not None
    assert r2.ok and r2.value is not None
    assert r1.value["amount_cents"] == 1250
    assert r2.value["amount_cents"] == 1250
    assert r2.value["customer_id"] == "cus_2"
    assert r2.value["status"] == "succeeded"
    assert r2.value["occurred_at"] == "2026-12-01T00:00:00Z"

    bad_scale = evaluate_mapping(
        mapping,
        {**v1_exact, "data": {**v1_exact["data"], "amount": "12.505"}},
    )
    assert not bad_scale.ok
    assert bad_scale.field == "amount_cents"


def test_default_forbidden_on_required_field_and_allowed_on_optional() -> None:
    mapping = {
        "dsl": "driftgate.map/1",
        "fields": {
            "id": {"from": ["$.id"], "transforms": [{"op": "default", "value": "x"}]},
        },
    }
    blocked = evaluate_mapping(mapping, {})
    assert not blocked.ok
    assert "disallowed" in (blocked.error or "")

    allowed = evaluate_mapping(mapping, {}, optional_fields={"id"})
    assert allowed.ok
    assert allowed.value == {"id": "x"}


def test_cross_field_line_items_invariant_catches_silent_unit_drift() -> None:
    now = datetime.now(UTC)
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
    raw_drifted = {
        "data": {
            "amount": 50,
            "line_items": [{"unit_cents": 2500, "qty": 2}],
        }
    }
    ok, err = evaluate_invariants(
        invariants,
        canonical={"amount_cents": 50, "occurred_at": now.isoformat().replace("+00:00", "Z")},
        raw_payload=raw_drifted,
        received_at=now,
    )
    assert not ok
    assert "Semantic invariant violation" in (err or "")

    stale_ok, stale_err = evaluate_invariants(
        invariants,
        canonical={
            "amount_cents": 5000,
            "occurred_at": (now - timedelta(hours=48)).isoformat().replace("+00:00", "Z"),
        },
        raw_payload=raw_drifted,
        received_at=now,
    )
    assert not stale_ok
    assert "outside" in (stale_err or "")


def test_contract_derivation_and_leaf_flattening() -> None:
    contract = derive_input_contract(
        {"dsl": "driftgate.map/1", "fields": {"a": {"from": ["$.x", "$.y.z"]}}}
    )
    assert contract["required_groups"][0]["any_of_paths"] == ["$.x", "$.y.z"]

    leaves = flatten_leaf_types({"id": "e1", "data": {"amount": 100}})
    assert leaves["$.id"][0] == "str"
    assert leaves["$.data.amount"][0] == "int"
