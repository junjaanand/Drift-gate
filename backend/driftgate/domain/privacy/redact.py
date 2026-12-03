import hashlib
import re
from typing import Any

SECRET_KEY_RE = re.compile(r"(secret|token|password|passwd|api_key|apikey|card|cvv|ssn)", re.I)
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9\-\s()]{7,18}[0-9]$")
IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")


def _short_hash(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()[:8]


def _redact_string(key_hint: str, val: str) -> str:
    if SECRET_KEY_RE.search(key_hint):
        return "[REDACTED]"
    s = val.strip()
    if EMAIL_RE.match(s):
        return f"user_{_short_hash(s)}@example.test"
    if IPV4_RE.match(s):
        octet = (int(_short_hash(s)[:2], 16) % 250) + 1
        return f"198.51.100.{octet}"
    if PHONE_RE.match(s) and ("phone" in key_hint.lower() or s.startswith("+")):
        return f"+1555010{_short_hash(s)[:4]}"
    if "name" in key_hint.lower():
        return f"Person_{_short_hash(s)[:4]}"
    # Preserve prefix_len shape for IDs (e.g., ch_abc123 -> ch_8f2a9c01)
    if "_" in s and len(s) <= 64 and not re.match(r"^\d{4}-\d{2}-\d{2}", s):
        prefix, _rest = s.split("_", 1)
        if prefix.isalpha() and len(prefix) <= 8:
            return f"{prefix}_{_short_hash(s)}"
    return val


def redact_payload(obj: Any, *, key_hint: str = "") -> Any:
    """Redact PII/secrets by field class while preserving numbers, timestamps, and shapes."""
    if isinstance(obj, dict):
        return {str(k): redact_payload(v, key_hint=str(k)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_payload(item, key_hint=key_hint) for item in obj[:20]]
    if isinstance(obj, str):
        return _redact_string(key_hint, obj)
    return obj
