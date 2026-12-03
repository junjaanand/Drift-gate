import math
import re
from typing import Any


def infer_value_shape(val: Any) -> str:
    """Summarize scalar shape for profile matching (prefix, length, date/email/numeric)."""
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        if 1_000_000_000 <= abs(val) < 10_000_000_000:
            return "epoch_s"
        if abs(val) >= 100_000_000_000:
            return "epoch_ms"
        return "int"
    if isinstance(val, float):
        return "float"
    if isinstance(val, str):
        s = val.strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", s):
            return "iso8601"
        if re.match(r"^-?\d+\.\d+$", s):
            return "decimal_str"
        if re.match(r"^-?\d+$", s):
            return "digit_str"
        if "@" in s and "." in s:
            return "email"
        if "_" in s:
            prefix = s.split("_", 1)[0]
            return f"id:{prefix}:{len(s)}"
        if re.match(r"^[A-Z]{3}$", s):
            return "iso_currency"
        return f"str:len~{min((len(s) // 4) * 4, 64)}"
    return "other"


def ks_statistic(sample_a: list[float], sample_b: list[float]) -> float:
    """Two-sample Kolmogorov-Smirnov statistic in pure Python (0.0 = identical, 1.0 = disjoint)."""
    if not sample_a or not sample_b:
        return 0.5
    a = sorted(sample_a)
    b = sorted(sample_b)
    na, nb = len(a), len(b)
    i = j = 0
    max_diff = 0.0
    while i < na and j < nb:
        if a[i] <= b[j]:
            v = a[i]
            while i < na and a[i] == v:
                i += 1
        else:
            v = b[j]
            while j < nb and b[j] == v:
                j += 1
        diff = abs(i / na - j / nb)
        if diff > max_diff:
            max_diff = diff
    if i < na or j < nb:
        max_diff = max(max_diff, abs(i / na - j / nb))
    return round(max_diff, 4)


def update_profile_stats(existing: dict[str, Any] | None, values: list[Any]) -> dict[str, Any]:
    """Maintain lightweight online summary profile per canonical field."""
    nums: list[float] = list((existing or {}).get("numeric_sample", []))
    shapes: dict[str, int] = dict((existing or {}).get("shapes", {}))
    distinct: set[str] = set((existing or {}).get("top_values", []))

    for v in values:
        sh = infer_value_shape(v)
        shapes[sh] = shapes.get(sh, 0) + 1
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            nums.append(float(v))
        elif isinstance(v, str) and len(v) <= 32 and len(distinct) < 50:
            distinct.add(v)

    nums = nums[-200:]
    median = sorted(nums)[len(nums) // 2] if nums else None
    dominant_shape = max(shapes.items(), key=lambda kv: kv[1])[0] if shapes else "unknown"
    return {
        "numeric_sample": nums,
        "median": median,
        "shapes": shapes,
        "dominant_shape": dominant_shape,
        "top_values": sorted(distinct)[:30],
        "n": (existing or {}).get("n", 0) + len(values),
        "std": _std(nums),
    }


def _std(nums: list[float]) -> float:
    if len(nums) < 2:
        return 0.0
    mean = sum(nums) / len(nums)
    return round(math.sqrt(sum((x - mean) ** 2 for x in nums) / len(nums)), 4)
