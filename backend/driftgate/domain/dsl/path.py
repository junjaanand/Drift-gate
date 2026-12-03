from typing import Any

MAX_PATH_DEPTH = 64
MAX_PATH_SEGMENTS = 64


class PathError(ValueError):
    """Raised when a JSONPath expression is invalid or exceeds depth bounds."""


def parse_jsonpath(path: str) -> list[str | int]:
    """Parse strict JSONPath subset (`$.a.b[0].c`) into field/index tokens."""
    if not isinstance(path, str) or not path.startswith("$"):
        raise PathError(f"Path must start with '$': {path!r}")
    if path == "$":
        return []
    if len(path) > 512:
        raise PathError("Path exceeds maximum length")

    tokens: list[str | int] = []
    i = 1
    n = len(path)
    while i < n:
        ch = path[i]
        if ch == ".":
            i += 1
            start = i
            while i < n and path[i] not in ".[":
                i += 1
            key = path[start:i]
            if not key:
                raise PathError(f"Empty field segment in path: {path!r}")
            tokens.append(key)
        elif ch == "[":
            end = path.find("]", i + 1)
            if end == -1:
                raise PathError(f"Unclosed bracket in path: {path!r}")
            idx_raw = path[i + 1 : end]
            if not idx_raw.isdigit():
                raise PathError(f"Array index must be non-negative integer: {path!r}")
            tokens.append(int(idx_raw))
            i = end + 1
        else:
            raise PathError(f"Unexpected character {ch!r} in path: {path!r}")

        if len(tokens) > MAX_PATH_SEGMENTS:
            raise PathError(f"Path depth exceeds limit ({MAX_PATH_SEGMENTS})")

    return tokens


def resolve_path(doc: Any, path: str) -> tuple[bool, Any]:
    """Resolve JSONPath against doc safely. Returns (found, value)."""
    tokens = parse_jsonpath(path)
    curr = doc
    for tok in tokens:
        if isinstance(tok, str):
            if not isinstance(curr, dict) or tok not in curr:
                return False, None
            curr = curr[tok]
        else:
            if not isinstance(curr, list) or tok < 0 or tok >= len(curr):
                return False, None
            curr = curr[tok]
    return True, curr


def flatten_leaf_types(
    doc: Any,
    *,
    prefix: str = "$",
    depth: int = 0,
    max_depth: int = MAX_PATH_DEPTH,
) -> dict[str, tuple[str, Any]]:
    """Flatten payload to {jsonpath: (type_tag, sample_value)} up to max_depth."""
    if depth > max_depth:
        return {}

    out: dict[str, tuple[str, Any]] = {}
    if isinstance(doc, dict):
        for k, v in doc.items():
            if not isinstance(k, str):
                continue
            child_path = f"{prefix}.{k}"
            if isinstance(v, (dict, list)):
                nested = flatten_leaf_types(
                    v, prefix=child_path, depth=depth + 1, max_depth=max_depth
                )
                out.update(nested)
            else:
                out[child_path] = (_scalar_type(v), v)
    elif isinstance(doc, list):
        for idx, item in enumerate(doc[:10]):
            child_path = f"{prefix}[{idx}]"
            if isinstance(item, (dict, list)):
                nested = flatten_leaf_types(
                    item, prefix=child_path, depth=depth + 1, max_depth=max_depth
                )
                out.update(nested)
            else:
                out[child_path] = (_scalar_type(item), item)
    else:
        out[prefix] = (_scalar_type(doc), doc)
    return out


def _scalar_type(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        return "int"
    if isinstance(val, float):
        return "float"
    if isinstance(val, str):
        return "str"
    return type(val).__name__.lower()
