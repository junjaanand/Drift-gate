import random

MAX_DELIVERY_ATTEMPTS = 8
BASE_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 300.0
BREAKER_FAILURE_THRESHOLD = 5
BREAKER_OPEN_SECONDS = 30.0


def parse_retry_after(header_val: str | None) -> float | None:
    """Parse numeric Retry-After seconds if provided."""
    if not header_val:
        return None
    val = header_val.strip()
    if val.isdigit():
        return min(float(val), MAX_BACKOFF_SECONDS)
    try:
        parsed = float(val)
        return min(max(parsed, 0.5), MAX_BACKOFF_SECONDS)
    except ValueError:
        return None


def compute_backoff_seconds(
    attempt: int,
    *,
    retry_after: str | None = None,
    jitter_fn: random.Random | None = None,
) -> float:
    """Exponential backoff (1s doubling to 5m, +-20% jitter), honoring Retry-After."""
    ra = parse_retry_after(retry_after)
    if ra is not None:
        return ra

    exp = min(BASE_BACKOFF_SECONDS * (2 ** max(attempt - 1, 0)), MAX_BACKOFF_SECONDS)
    rng = jitter_fn or random
    factor = rng.uniform(0.8, 1.2)
    return round(min(exp * factor, MAX_BACKOFF_SECONDS), 3)


def is_transient_status(status_code: int) -> bool:
    return status_code == 429 or 500 <= status_code <= 599
