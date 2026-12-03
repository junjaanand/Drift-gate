from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from driftgate.domain.dsl.path import resolve_path


def evaluate_invariants(
    invariants: list[dict[str, Any]],
    *,
    canonical: dict[str, Any],
    raw_payload: dict[str, Any],
    received_at: datetime,
) -> tuple[bool, str | None]:
    """Evaluate safe declarative invariant AST expressions (fail closed on error)."""
    for inv in invariants:
        if not isinstance(inv, dict):
            return False, "Malformed invariant rule"
        kind = inv.get("kind")

        if kind == "temporal_window":
            field = str(inv.get("field", "occurred_at"))
            past_hours = int(inv.get("max_past_hours", 24))
            future_mins = int(inv.get("max_future_minutes", 5))
            raw_dt = canonical.get(field)
            if not isinstance(raw_dt, str):
                return False, f"Temporal invariant failed: {field} is not ISO string"
            try:
                dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                ref = (
                    received_at.astimezone(UTC)
                    if received_at.tzinfo
                    else received_at.replace(tzinfo=UTC)
                )
                lo = ref - timedelta(hours=past_hours)
                hi = ref + timedelta(minutes=future_mins)
                if dt < lo or dt > hi:
                    return (
                        False,
                        f"Timestamp {raw_dt} outside [{past_hours}h past, {future_mins}m future]",
                    )
            except ValueError as exc:
                return False, f"Invalid ISO datetime for {field}: {exc}"

        elif kind == "line_items_sum":
            # Cross-field semantic check: canonical[total_field] == sum(item[unit] * item[qty])
            total_field = str(inv.get("canonical_total_field", "amount_cents"))
            items_path = str(inv.get("items_path", "$.data.line_items"))
            unit_key = str(inv.get("unit_field", "unit_cents"))
            qty_key = str(inv.get("qty_field", "qty"))

            found, items = resolve_path(raw_payload, items_path)
            if not found or not isinstance(items, list) or not items:
                continue  # No redundant line_items present on this payload

            try:
                expected_sum = sum(
                    Decimal(str(it[unit_key])) * Decimal(str(it[qty_key]))
                    for it in items
                    if isinstance(it, dict)
                )
                actual = Decimal(str(canonical.get(total_field)))
                if actual != expected_sum:
                    return (
                        False,
                        f"Semantic invariant violation: {total_field}={actual} != {expected_sum}",
                    )
            except Exception as exc:
                return False, f"Line items invariant error: {exc}"

        elif kind == "gt":
            field = str(inv["field"])
            threshold = Decimal(str(inv["value"]))
            try:
                if Decimal(str(canonical.get(field))) <= threshold:
                    return False, f"Invariant failed: {field} <= {threshold}"
            except Exception:
                return False, f"Invariant failed: {field} non-numeric"

        else:
            return False, f"Unsupported invariant kind: {kind!r}"

    return True, None
