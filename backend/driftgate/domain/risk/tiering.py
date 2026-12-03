from typing import Any


def compute_risk_tier(
    *,
    mapping: dict[str, Any],
    origin: str,
    verification: dict[str, Any],
    parent_mapping: dict[str, Any] | None = None,
    docs_mismatch: bool = False,
) -> tuple[str, list[str]]:
    """Deterministically compute R0-R4 risk tier (never computed by LLM)."""
    reasons: list[str] = []
    if not verification.get("hard_passed", False):
        reasons.append("verification_failed")
        return "R4", reasons

    checks_by_id = {c["id"]: c for c in verification.get("checks", [])}
    fields = mapping.get("fields", {})
    parent_fields = (parent_mapping or {}).get("fields", {})

    uses_scale_op = False
    uses_non_identity_tx = False
    for fname, spec in fields.items():
        if parent_fields and parent_fields.get(fname) == spec:
            continue  # Unchanged baseline field does not elevate risk of a pure remap
        for tx in spec.get("transforms", []):
            op = tx.get("op")
            if op in {"mul", "div", "to_decimal_minor"}:
                uses_scale_op = True
            elif op in {"enum_map", "parse_datetime", "to_int", "split", "join", "pick"}:
                uses_non_identity_tx = True

    if checks_by_id.get("V7", {}).get("result") == "warn":
        reasons.append("v7_profile_shift")
    if uses_scale_op:
        reasons.append("scale_or_minor_unit_transform")
    if docs_mismatch:
        reasons.append("docs_vs_observation_mismatch")
    if checks_by_id.get("V10", {}).get("result") == "warn":
        reasons.append("low_source_key_coverage")

    if "v7_profile_shift" in reasons or "scale_or_minor_unit_transform" in reasons or docs_mismatch:
        return "R3", reasons

    if origin == "llm":
        reasons.append("llm_authored")
    if uses_non_identity_tx:
        reasons.append("type_or_format_transform")

    if origin == "llm" or uses_non_identity_tx or "low_source_key_coverage" in reasons:
        return "R2", reasons

    if origin == "heuristic":
        reasons.append("pure_path_remap_heuristic")
        return "R1", reasons

    return "R0", ["additive_or_benign"]


def is_auto_activatable(autonomy_level: str, risk_tier: str) -> bool:
    """R3 and R4 never auto-activate regardless of workspace autonomy setting."""
    if risk_tier in {"R3", "R4"}:
        return False
    if autonomy_level == "L2" and risk_tier in {"R0", "R1"}:
        return True
    if autonomy_level == "L3" and risk_tier in {"R0", "R1", "R2"}:
        return True
    return False
