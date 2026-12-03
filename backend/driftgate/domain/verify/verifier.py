import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from jsonschema import ValidationError as JsonSchemaError
from jsonschema import validate as jsonschema_validate
from pydantic import BaseModel, ValidationError

from driftgate.domain.diffing.profiles import ks_statistic
from driftgate.domain.dsl.invariants import evaluate_invariants
from driftgate.domain.dsl.path import flatten_leaf_types, resolve_path
from driftgate.domain.verify.sandbox import run_mapping_in_sandbox, run_rendered_code_in_sandbox

MAX_WALL_MS = 1500
MAX_MAPPING_BYTES = 32_768


def _canonical_hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def verify_candidate_mapping(
    *,
    mapping: dict[str, Any],
    case_payloads: list[dict[str, Any]],
    golden_samples: list[dict[str, Any]],
    canonical_schema: dict[str, Any],
    canonical_model: type[BaseModel] | None = None,
    invariants: list[dict[str, Any]] | None = None,
    profiles: dict[str, dict[str, Any]] | None = None,
    received_at: datetime | None = None,
    optional_fields: set[str] | None = None,
    rendered_code: str | None = None,
    rendered_fn_name: str | None = None,
) -> dict[str, Any]:
    """Run deterministic checks V1-V11 inside isolated sandbox and return report."""
    checks: list[dict[str, Any]] = []
    ref_time = received_at or datetime.now(UTC)

    # V1 & V8 & V9: Run twice in sandbox over case payloads
    ok_run1, res1, wall1, err1 = run_mapping_in_sandbox(
        mapping=mapping, payloads=case_payloads, optional_fields=optional_fields
    )
    ok_run2, res2, _wall2, _err2 = run_mapping_in_sandbox(
        mapping=mapping, payloads=case_payloads, optional_fields=optional_fields
    )

    mapped_ok = sum(1 for r in res1 if r.get("ok")) if ok_run1 else 0
    v1_pass = ok_run1 and mapped_ok == len(case_payloads) and len(case_payloads) > 0
    checks.append(
        {
            "id": "V1",
            "result": "pass" if v1_pass else "fail",
            **(
                {"detail": err1 or f"{mapped_ok}/{len(case_payloads)} mapped"}
                if not v1_pass
                else {}
            ),
        }
    )

    # V2: Canonical Pydantic + JSON Schema validity
    v2_errors: list[str] = []
    canonical_outputs: list[dict[str, Any]] = []
    for idx, r in enumerate(res1):
        if not r.get("ok") or r.get("value") is None:
            v2_errors.append(f"payload[{idx}] unmapped")
            continue
        val = r["value"]
        try:
            if canonical_model is not None:
                parsed = canonical_model.model_validate(val)
                canon = json.loads(parsed.model_dump_json())
            else:
                jsonschema_validate(instance=val, schema=canonical_schema)
                canon = val
            canonical_outputs.append(canon)
        except (ValidationError, JsonSchemaError) as exc:
            v2_errors.append(f"payload[{idx}]: {exc}")

    v2_pass = v1_pass and not v2_errors
    checks.append(
        {
            "id": "V2",
            "result": "pass" if v2_pass else "fail",
            **({"detail": v2_errors[0]} if v2_errors else {}),
        }
    )

    # V3: Declared invariants + temporal sanity
    v3_errors: list[str] = []
    for idx, (canon, raw) in enumerate(zip(canonical_outputs, case_payloads, strict=False)):
        inv_ok, inv_err = evaluate_invariants(
            invariants or [], canonical=canon, raw_payload=raw, received_at=ref_time
        )
        if not inv_ok:
            v3_errors.append(f"payload[{idx}]: {inv_err}")
            break
    v3_pass = v2_pass and not v3_errors
    checks.append(
        {
            "id": "V3",
            "result": "pass" if v3_pass else "fail",
            **({"detail": v3_errors[0]} if v3_errors else {}),
        }
    )

    # V4: Backward compatibility against golden corpus
    golden_identical = 0
    golden_total = len(golden_samples)
    if golden_total > 0:
        g_payloads = [g["raw"] for g in golden_samples]
        g_ok, g_res, _gw, _gerr = run_mapping_in_sandbox(
            mapping=mapping, payloads=g_payloads, optional_fields=optional_fields
        )
        if g_ok:
            for gs, gr in zip(golden_samples, g_res, strict=False):
                if gr.get("ok") and _canonical_hash(gr["value"]) == _canonical_hash(
                    gs["expected_canonical"]
                ):
                    golden_identical += 1
    v4_pass = golden_identical == golden_total
    checks.append(
        {
            "id": "V4",
            "result": "pass" if v4_pass else "fail",
            "golden": {"samples": golden_total, "identical": golden_identical},
        }
    )

    # V5: Non-degeneracy (no literal defaults on required fields, unique IDs, non-constant values)
    v5_reason: str | None = None
    opt = optional_fields or set()
    for r in res1:
        mp = r.get("matched_paths") or {}
        for f, p in mp.items():
            if p == "<default>" and f not in opt:
                v5_reason = f"Required field {f!r} sourced from literal default"
                break
        if v5_reason:
            break

    if not v5_reason and len(canonical_outputs) >= 2:
        ids = [c.get("id") for c in canonical_outputs if c.get("id") is not None]
        if len(ids) == len(canonical_outputs) and len(set(ids)) < len(ids):
            v5_reason = "id uniqueness ratio < 1.0 across batch"

    if not v5_reason and len(canonical_outputs) >= 5:
        for req_f in canonical_schema.get("required", []):
            if req_f in opt:
                continue
            if not (req_f == "id" or req_f.endswith("_id")):
                continue
            vals = [c.get(req_f) for c in canonical_outputs]
            if len(set(map(str, vals))) == 1:
                v5_reason = f"Identifier field {req_f!r} is constant across {len(vals)} events"
                break

    checks.append(
        {
            "id": "V5",
            "result": "pass" if v5_reason is None else "fail",
            **({"detail": v5_reason} if v5_reason else {}),
        }
    )

    # V6: Provenance (every active used path exists in payloads; no duplicate source paths)
    v6_reason: str | None = None
    all_sample_payloads = case_payloads + [g["raw"] for g in golden_samples]
    used_sources: dict[str, set[str]] = {}
    for r in res1:
        for f, p in (r.get("matched_paths") or {}).items():
            if p == "<default>":
                continue
            used_sources.setdefault(f, set()).add(p)

    # Ensure every configured candidate path exists in at least one payload OR was matched
    for fname, paths in used_sources.items():
        for p in paths:
            if not any(resolve_path(sp, p)[0] for sp in all_sample_payloads):
                v6_reason = f"Path {p!r} for {fname!r} missing from all payloads"
                break
        if v6_reason:
            break

    if not v6_reason:
        seen_paths: dict[str, str] = {}
        for fname, paths in used_sources.items():
            for p in paths:
                if p in seen_paths and seen_paths[p] != fname:
                    v6_reason = f"Fields {seen_paths[p]!r} and {fname!r} share source path {p!r}"
                    break
                seen_paths[p] = fname
            if v6_reason:
                break

    checks.append(
        {
            "id": "V6",
            "result": "pass" if v6_reason is None else "fail",
            **({"detail": v6_reason} if v6_reason else {}),
        }
    )

    # V7: Soft profile conformance (KS statistic + median ratio against history)
    v7_result = "pass"
    v7_evidence: dict[str, Any] = {}
    if profiles and canonical_outputs:
        for fname, prof in profiles.items():
            hist_nums = prof.get("numeric_sample") or []
            hist_med = prof.get("median")
            if hist_nums and hist_med:
                cand_nums = [
                    float(c[fname])
                    for c in canonical_outputs
                    if isinstance(c.get(fname), (int, float))
                ]
                if cand_nums:
                    ks = ks_statistic(cand_nums, hist_nums)
                    cand_med = sorted(cand_nums)[len(cand_nums) // 2]
                    med_ratio = round(cand_med / hist_med, 4) if hist_med else 1.0
                    ks_limit = 0.45 if len(hist_nums) >= 15 and len(cand_nums) >= 10 else 0.75
                    if ks > ks_limit or med_ratio < 0.1 or med_ratio > 10.0:
                        v7_result = "warn"
                        v7_evidence = {"field": fname, "ks": ks, "median_ratio": med_ratio}
                        break
    checks.append(
        {"id": "V7", "result": v7_result, **({"evidence": v7_evidence} if v7_evidence else {})}
    )

    # V8: Determinism
    v8_pass = ok_run1 and ok_run2 and _canonical_hash(res1) == _canonical_hash(res2)
    checks.append({"id": "V8", "result": "pass" if v8_pass else "fail"})

    # V9: Cost & execution budget
    map_bytes = len(json.dumps(mapping).encode("utf-8"))
    v9_pass = ok_run1 and wall1 <= MAX_WALL_MS and map_bytes <= MAX_MAPPING_BYTES
    checks.append({"id": "V9", "result": "pass" if v9_pass else "fail"})

    # V10: Source-key coverage (soft check)
    total_leaves = 0
    consumed_leaves = 0
    for idx, p in enumerate(case_payloads):
        leaves = flatten_leaf_types(p)
        total_leaves += len(leaves)
        matched_set = (
            set((res1[idx].get("matched_paths") or {}).values()) if idx < len(res1) else set()
        )
        consumed_leaves += sum(1 for lp in leaves if lp in matched_set)
    cov_ratio = round(consumed_leaves / max(total_leaves, 1), 3)
    v10_result = "pass" if cov_ratio >= 0.40 else "warn"
    checks.append({"id": "V10", "result": v10_result, "coverage": cov_ratio})

    required_hard = {"V1", "V2", "V3", "V4", "V5", "V6", "V8", "V9"}
    if rendered_code and rendered_fn_name:
        r_ok, r_out, r_err = run_rendered_code_in_sandbox(
            code=rendered_code, fn_name=rendered_fn_name, payloads=case_payloads
        )
        v11_match = (
            r_ok
            and len(r_out) == len(res1)
            and all(
                ro.get("ok")
                and dsl_r.get("ok")
                and _canonical_hash(ro.get("value")) == _canonical_hash(dsl_r.get("value"))
                for ro, dsl_r in zip(r_out, res1, strict=False)
            )
        )
        checks.append(
            {
                "id": "V11",
                "result": "pass" if v11_match else "fail",
                **({"detail": r_err or "Rendered code diverged"} if not v11_match else {}),
            }
        )
        required_hard.add("V11")

    hard_passed = all(c["result"] == "pass" for c in checks if c["id"] in required_hard)

    return {
        "hard_passed": hard_passed,
        "coverage": {"payloads": len(case_payloads), "mapped_ok": mapped_ok},
        "checks": checks,
        "sandbox": {"wall_ms": wall1},
        "sample_pairs": [
            {"raw": p, "canonical": canonical_outputs[i] if i < len(canonical_outputs) else None}
            for i, p in enumerate(case_payloads[:5])
        ],
    }
