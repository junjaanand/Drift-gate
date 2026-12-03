import hashlib
import json
from typing import Any


def extract_dedup_and_type(raw_body: bytes) -> tuple[str, str | None, str | None]:
    """Cheaply extract (dedup_key, external_id, event_type) without failing on bad JSON."""
    body_sha = hashlib.sha256(raw_body).hexdigest()
    try:
        parsed: Any = json.loads(raw_body)
        if isinstance(parsed, dict):
            ext_id = parsed.get("id") or parsed.get("event_id") or parsed.get("delivery_id")
            evt_type = (
                parsed.get("type")
                or parsed.get("event_type")
                or parsed.get("event")
                or parsed.get("topic")
            )
            dedup = str(ext_id) if isinstance(ext_id, (str, int)) and str(ext_id) else body_sha
            return (
                dedup,
                str(ext_id) if ext_id is not None else None,
                str(evt_type) if isinstance(evt_type, str) else None,
            )
    except Exception:
        pass
    return body_sha, None, None
