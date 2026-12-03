import hashlib
import json
from typing import Any

from driftgate.domain.dsl.interpreter import evaluate_mapping
from driftgate.domain.dsl.path import flatten_leaf_types, resolve_path


def _expected_schema_constraints(f_schema: dict[str, Any]) -> tuple[set[str], list[Any] | None]:
    """Extract allowed JSON Schema primitive types and enum constraints."""
    variants = [
        v
        for v in (f_schema.get("anyOf") or [f_schema])
        if isinstance(v, dict) and v.get("type") != "null"
    ]
    types: set[str] = set()
    enum_vals: list[Any] | None = None
    for var in variants:
        t = var.get("type")
        if isinstance(t, str):
            types.add(t)
        elif isinstance(t, list):
            types.update(str(x) for x in t if x != "null")
        if isinstance(var.get("enum"), list):
            enum_vals = var["enum"]
    return types, enum_vals


def _matches_json_types(val: Any, allowed_types: set[str]) -> bool:
    if not allowed_types or val is None:
        return True
    if "integer" in allowed_types and isinstance(val, int) and not isinstance(val, bool):
        return True
    if "number" in allowed_types and isinstance(val, (int, float)) and not isinstance(val, bool):
        return True
    if "string" in allowed_types and isinstance(val, str):
        return True
    if "boolean" in allowed_types and isinstance(val, bool):
        return True
    if "array" in allowed_types and isinstance(val, list):
        return True
    if "object" in allowed_types and isinstance(val, dict):
        return True
    return False


def compute_structural_diff(
    mapping: dict[str, Any],
    payloads: list[dict[str, Any]],
    canonical_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare active mapping against batch of quarantined payloads and compute fingerprint."""
    fields = mapping.get("fields", {})
    schema_props = (canonical_schema or {}).get("properties", {})
    all_leaves: dict[str, str] = {}
    sample_values: dict[str, Any] = {}
    consumed_paths: set[str] = set()

    for spec in fields.values():
        if isinstance(spec, dict) and isinstance(spec.get("from"), list):
            for p in spec["from"]:
                consumed_paths.add(p)

    for payload in payloads:
        for path, (typ, val) in flatten_leaf_types(payload).items():
            if path not in all_leaves:
                all_leaves[path] = typ
                sample_values[path] = val

    missing_fields: list[dict[str, Any]] = []
    type_changed: list[dict[str, Any]] = []

    for field_name, spec in fields.items():
        if not isinstance(spec, dict):
            continue
        candidates = spec.get("from", [])
        found_any = False
        for path in candidates:
            for payload in payloads:
                ok, val = resolve_path(payload, path)
                if ok and val is not None:
                    found_any = True
                    break
            if found_any:
                break
        if not found_any:
            missing_fields.append({"field": field_name, "expected_paths": candidates})

    # Inspect type, format, or enum mismatches generically via schema + DSL transform check
    for field_name, spec in fields.items():
        if not isinstance(spec, dict) or not schema_props:
            continue
        f_schema = schema_props.get(field_name)
        if not isinstance(f_schema, dict):
            continue
        allowed_types, enum_vals = _expected_schema_constraints(f_schema)
        for path in spec.get("from", []):
            if path not in all_leaves:
                continue
            sample_payload = next(
                (p for p in payloads if resolve_path(p, path)[0]),
                None,
            )
            if sample_payload is None:
                continue
            single_res = evaluate_mapping(
                {"dsl": "driftgate.map/1", "fields": {field_name: spec}}, sample_payload
            )
            if not single_res.ok or single_res.value is None:
                type_changed.append(
                    {"field": field_name, "path": path, "observed_type": all_leaves[path]}
                )
                break
            transformed = single_res.value.get(field_name)
            if enum_vals is not None and transformed is not None and transformed not in enum_vals:
                type_changed.append(
                    {"field": field_name, "path": path, "observed_type": f"enum:{transformed!r}"}
                )
                break
            if allowed_types and not _matches_json_types(transformed, allowed_types):
                type_changed.append(
                    {"field": field_name, "path": path, "observed_type": all_leaves[path]}
                )
                break

    added_paths = [
        {"path": p, "type": t, "sample": sample_values[p]}
        for p, t in sorted(all_leaves.items())
        if p not in consumed_paths
    ]

    fp_tuples: list[tuple[str, str, str, str]] = []
    for m in missing_fields:
        for p in m["expected_paths"]:
            fp_tuples.append(("missing", p, "expected", "absent"))
    for tc in type_changed:
        fp_tuples.append(("type_changed", tc["path"], "expected", tc["observed_type"]))
    for ap in added_paths:
        fp_tuples.append(("added", ap["path"], "absent", ap["type"]))

    fp_tuples.sort()
    fp_hash = hashlib.sha256(json.dumps(fp_tuples).encode("utf-8")).hexdigest()

    return {
        "fingerprint": fp_hash,
        "missing_fields": missing_fields,
        "type_changed": type_changed,
        "added_paths": added_paths,
        "observed_paths": sorted(all_leaves.keys()),
        "observed_types": all_leaves,
        "sample_values": sample_values,
    }
