import json

import httpx

from driftgate.config import settings
from driftgate.domain.ssrf import validate_outbound_url

MAX_DOCS_BYTES = 204_800  # 200 KB cap


async def fetch_allowlisted_docs(url: str) -> str:
    """Fetch changelog from allowlisted host with SSRF guard, 200 KB cap, and no redirects."""
    allowlist = {h.strip().lower() for h in settings.docs_allowlist.split(",") if h.strip()}
    validate_outbound_url(url, demo_mode=settings.demo_mode, allowlist_hosts=allowlist)

    async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        raw = resp.content[:MAX_DOCS_BYTES]
        text_body = raw.decode("utf-8", errors="replace")
        try:
            parsed = json.loads(text_body)
            if isinstance(parsed, dict) and "releases" in parsed:
                return "\n".join(
                    f"{r.get('version', '')}: {r.get('notes', '')}"
                    for r in parsed["releases"]
                    if isinstance(r, dict)
                )
        except json.JSONDecodeError:
            pass
        return text_body
