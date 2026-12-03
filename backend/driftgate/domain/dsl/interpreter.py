import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from typing import Any

from driftgate.domain.dsl.path import PathError, parse_jsonpath, resolve_path

MAX_OPS_PER_FIELD = 8
MAX_OUTPUT_BYTES = 262_144
ALLOWED_SCALES = {10, 100, 1000}


@dataclass(frozen=True)
class DSLResult:
    ok: bool
    value: dict[str, Any] | None = None
    error: str | None = None
    field: str | None = None
    matched_paths: dict[str, str] | None = None


def _to_decimal(val: Any) -> Decimal | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, str)):
        try:
            return Decimal(str(val).strip())
        except (InvalidOperation, ValueError):
            return None
    if isinstance(val, float):
        try:
            return Decimal(str(val))
        except (InvalidOperation, ValueError):
            return None
    return None


def _apply_op(
    val: Any, op_spec: dict[str, Any], *, field_optional: bool
) -> tuple[bool, Any, str | None]:
    op = op_spec.get("op")
    if not isinstance(op, str):
        return False, None, "Missing op name"

    if op == "trim":
        if not isinstance(val, str):
            return False, None, f"trim expects str, got {type(val).__name__}"
        return True, val.strip(), None

    if op == "lower":
        if not isinstance(val, str):
            return False, None, f"lower expects str, got {type(val).__name__}"
        return True, val.lower(), None

    if op == "upper":
        if not isinstance(val, str):
            return False, None, f"upper expects str, got {type(val).__name__}"
        return True, val.upper(), None

    if op == "to_str":
        if val is None:
            return False, None, "Cannot convert None via to_str"
        return True, str(val), None

    if op == "to_int":
        if isinstance(val, bool):
            return False, None, "Cannot convert bool to int"
        if isinstance(val, int):
            return True, val, None
        dec = _to_decimal(val)
        if dec is None:
            return False, None, f"Cannot parse int from {val!r}"
        if op_spec.get("round") is True:
            return True, int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP)), None
        if dec != dec.to_integral_value():
            return False, None, f"Non-integral value {val!r} requires explicit round=true"
        return True, int(dec), None

    if op == "to_decimal_minor":
        if (
            op_spec.get("int_passthrough") is True
            and isinstance(val, int)
            and not isinstance(val, bool)
        ):
            return True, val, None
        scale = op_spec.get("scale", 2)
        if not isinstance(scale, int) or scale < 0 or scale > 6:
            return False, None, f"Invalid scale {scale!r}"
        dec = _to_decimal(val)
        if dec is None:
            return False, None, f"Cannot parse decimal from {val!r}"
        minor = dec * (Decimal(10) ** scale)
        if minor != minor.to_integral_value():
            return False, None, f"Value {val!r} has more fractional digits than scale {scale}"
        return True, int(minor), None

    if op in ("mul", "div"):
        k = op_spec.get("k")
        if k not in ALLOWED_SCALES:
            return False, None, f"Scale factor k={k!r} not in allowlist {sorted(ALLOWED_SCALES)}"
        dec = _to_decimal(val)
        if dec is None:
            return False, None, f"Cannot apply {op} to {val!r}"
        res = dec * Decimal(k) if op == "mul" else dec / Decimal(k)
        if res == res.to_integral_value():
            return True, int(res), None
        return True, float(res), None

    if op == "enum_map":
        mapping = op_spec.get("map")
        if not isinstance(mapping, dict):
            return False, None, "enum_map requires dict 'map'"
        key = str(val) if not isinstance(val, str) else val
        if key not in mapping:
            return False, None, f"Unmapped enum value {val!r}"
        return True, mapping[key], None

    if op == "parse_datetime":
        formats = op_spec.get("formats") or ["epoch_s", "epoch_ms", "iso8601"]
        utc_policy = op_spec.get("naive_utc", True)
        if isinstance(val, (int, float, Decimal)) and not isinstance(val, bool):
            num = float(val)
            if "epoch_ms" in formats and abs(num) >= 1e11:
                return True, datetime.fromtimestamp(num / 1000.0, tz=UTC), None
            if "epoch_s" in formats and abs(num) < 1e11:
                return True, datetime.fromtimestamp(num, tz=UTC), None
        if isinstance(val, str):
            s = val.strip()
            if s.isdigit() and ("epoch_s" in formats or "epoch_ms" in formats):
                num = float(s)
                if "epoch_ms" in formats and num >= 1e11:
                    return True, datetime.fromtimestamp(num / 1000.0, tz=UTC), None
                if "epoch_s" in formats:
                    return True, datetime.fromtimestamp(num, tz=UTC), None
            if "iso8601" in formats:
                try:
                    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        if not utc_policy:
                            return False, None, "Naive datetime rejected without naive_utc=true"
                        dt = dt.replace(tzinfo=UTC)
                    return True, dt.astimezone(UTC), None
                except ValueError:
                    pass
            if "rfc2822" in formats:
                try:
                    dt = parsedate_to_datetime(s)
                    if dt.tzinfo is None:
                        if not utc_policy:
                            return False, None, "Naive rfc2822 datetime rejected"
                        dt = dt.replace(tzinfo=UTC)
                    return True, dt.astimezone(UTC), None
                except (TypeError, ValueError):
                    pass
        return False, None, f"Could not parse datetime from {val!r}"

    if op == "to_iso":
        if isinstance(val, datetime):
            dt = val.astimezone(UTC) if val.tzinfo else val.replace(tzinfo=UTC)
            return True, dt.isoformat().replace("+00:00", "Z"), None
        return False, None, f"to_iso expects datetime, got {type(val).__name__}"

    if op == "split":
        sep = op_spec.get("sep", " ")
        if not isinstance(val, str) or not isinstance(sep, str) or not sep:
            return False, None, "split expects string input and non-empty sep"
        return True, val.split(sep), None

    if op == "join":
        sep = op_spec.get("sep", " ")
        if not isinstance(val, list) or not isinstance(sep, str):
            return False, None, "join expects list input and string sep"
        return True, sep.join(str(x) for x in val), None

    if op == "pick":
        idx = op_spec.get("index")
        if not isinstance(val, list) or not isinstance(idx, int):
            return False, None, "pick expects list input and integer index"
        if idx < 0 or idx >= len(val):
            return False, None, f"pick index {idx} out of bounds for length {len(val)}"
        return True, val[idx], None

    if op == "default":
        if not field_optional:
            return False, None, "default() is disallowed on required canonical fields"
        return True, op_spec.get("value"), None

    return False, None, f"Unknown DSL op {op!r}"


def evaluate_mapping(
    mapping: dict[str, Any],
    payload: Any,
    *,
    optional_fields: set[str] | None = None,
) -> DSLResult:
    """Pure, total, deterministic interpreter for `driftgate.map/1`."""
    try:
        if not isinstance(mapping, dict) or mapping.get("dsl") != "driftgate.map/1":
            return DSLResult(ok=False, error="Invalid or unsupported mapping DSL version")
        if not isinstance(payload, dict):
            return DSLResult(ok=False, error="Payload root must be a JSON object")

        fields = mapping.get("fields")
        if not isinstance(fields, dict):
            return DSLResult(ok=False, error="Mapping 'fields' must be an object")

        opt_set = optional_fields or set()
        result: dict[str, Any] = {}
        matched: dict[str, str] = {}

        for field_name, spec in fields.items():
            if not isinstance(field_name, str) or not isinstance(spec, dict):
                return DSLResult(ok=False, error=f"Malformed field spec for {field_name!r}")

            candidates = spec.get("from")
            if not isinstance(candidates, list) or not candidates:
                return DSLResult(
                    ok=False, field=field_name, error="Field 'from' must be a non-empty path list"
                )

            found_val: Any = None
            found_path: str | None = None
            for path in candidates:
                try:
                    ok_path, candidate_val = resolve_path(payload, path)
                except PathError as exc:
                    return DSLResult(ok=False, field=field_name, error=str(exc))
                if ok_path and candidate_val is not None:
                    found_val = candidate_val
                    found_path = path
                    break

            transforms = spec.get("transforms", [])
            if not isinstance(transforms, list):
                return DSLResult(ok=False, field=field_name, error="transforms must be a list")
            if len(transforms) > MAX_OPS_PER_FIELD:
                return DSLResult(
                    ok=False,
                    field=field_name,
                    error=f"Exceeded max {MAX_OPS_PER_FIELD} ops per field",
                )

            field_is_optional = field_name in opt_set

            if found_path is None:
                # Allow literal default only if explicitly configured and field is optional
                if (
                    len(transforms) == 1
                    and isinstance(transforms[0], dict)
                    and transforms[0].get("op") == "default"
                ):
                    ok_op, out_val, err = _apply_op(
                        None, transforms[0], field_optional=field_is_optional
                    )
                    if not ok_op:
                        return DSLResult(ok=False, field=field_name, error=err)
                    result[field_name] = out_val
                    matched[field_name] = "<default>"
                    continue
                if field_is_optional:
                    result[field_name] = None
                    continue
                return DSLResult(
                    ok=False,
                    field=field_name,
                    error=f"Missing required candidate paths: {candidates}",
                )

            curr = found_val
            for op_spec in transforms:
                if not isinstance(op_spec, dict):
                    return DSLResult(ok=False, field=field_name, error="Transform op must be dict")
                ok_op, curr, err = _apply_op(curr, op_spec, field_optional=field_is_optional)
                if not ok_op:
                    return DSLResult(ok=False, field=field_name, error=err)

            result[field_name] = curr
            matched[field_name] = found_path

        encoded_size = len(json.dumps(result, default=str).encode("utf-8"))
        if encoded_size > MAX_OUTPUT_BYTES:
            return DSLResult(ok=False, error=f"Output exceeds max size ({MAX_OUTPUT_BYTES} bytes)")

        return DSLResult(ok=True, value=result, matched_paths=matched)
    except Exception as exc:  # Totality guarantee: never raise
        return DSLResult(ok=False, error=f"Unexpected interpreter error: {exc}")


def derive_input_contract(mapping: dict[str, Any]) -> dict[str, Any]:
    """Tolerant reader: derive required candidate path groups directly from active mapping."""
    fields = mapping.get("fields", {})
    groups: list[dict[str, Any]] = []
    for field_name, spec in fields.items():
        if isinstance(spec, dict) and isinstance(spec.get("from"), list):
            # Validate paths eagerly
            for p in spec["from"]:
                parse_jsonpath(p)
            groups.append({"field": field_name, "any_of_paths": list(spec["from"])})
    return {"dsl": mapping.get("dsl"), "required_groups": groups}


def mapping_digest(mapping: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(mapping, sort_keys=True).encode("utf-8")).hexdigest()
