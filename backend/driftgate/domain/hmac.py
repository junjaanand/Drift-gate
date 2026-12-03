import hashlib
import hmac
import time


class SignatureError(ValueError):
    """Raised when webhook signature header or HMAC verification fails."""


def parse_signature_header(header: str) -> tuple[int, list[str]]:
    """Parse `t=<unix_ts>,v1=<hex_sig>` header into (timestamp, signatures)."""
    if not header:
        raise SignatureError("Missing signature header")

    ts: int | None = None
    sigs: list[str] = []

    for part in header.split(","):
        part = part.strip()
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k == "t":
            try:
                ts = int(v)
            except ValueError as exc:
                raise SignatureError("Invalid timestamp in signature header") from exc
        elif k == "v1" and v:
            sigs.append(v)

    if ts is None or not sigs:
        raise SignatureError("Signature header must contain t=<ts> and v1=<hex>")
    return ts, sigs


def compute_hmac_v1(secret: str, timestamp: int, raw_body: bytes) -> str:
    """Compute hex HMAC-SHA256 over `<timestamp>.<raw_body>`."""
    signed_payload = f"{timestamp}.".encode() + raw_body
    return hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()


def verify_hmac_signature(
    *,
    secret: str,
    header: str,
    raw_body: bytes,
    now_ts: int | None = None,
    tolerance_seconds: int = 300,
) -> int:
    """Verify exact-byte HMAC-SHA256 and timestamp window. Returns verified timestamp."""
    ts, sigs = parse_signature_header(header)
    current = int(time.time()) if now_ts is None else now_ts
    if abs(current - ts) > tolerance_seconds:
        raise SignatureError(f"Signature timestamp outside ±{tolerance_seconds}s window")

    expected = compute_hmac_v1(secret, ts, raw_body)
    if not any(hmac.compare_digest(expected, candidate) for candidate in sigs):
        raise SignatureError("Invalid HMAC signature")
    return ts


def build_signature_header(secret: str, raw_body: bytes, timestamp: int | None = None) -> str:
    """Create `t=<ts>,v1=<hex>` signature header over exact bytes."""
    ts = int(time.time()) if timestamp is None else timestamp
    sig = compute_hmac_v1(secret, ts, raw_body)
    return f"t={ts},v1={sig}"
