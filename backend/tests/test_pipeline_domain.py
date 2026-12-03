import random

import pytest

from driftgate.domain.retry import compute_backoff_seconds, is_transient_status
from driftgate.domain.ssrf import SSRFError, validate_outbound_url


def test_backoff_and_retry_after() -> None:
    rng = random.Random(42)
    assert compute_backoff_seconds(1, retry_after="7", jitter_fn=rng) == 7.0
    d3 = compute_backoff_seconds(3, jitter_fn=rng)
    assert 3.2 <= d3 <= 4.8
    assert is_transient_status(429)
    assert is_transient_status(503)
    assert not is_transient_status(422)


def test_ssrf_blocks_private_and_metadata_ips() -> None:
    validate_outbound_url("http://consumer-demo:8002/events", demo_mode=True)

    with pytest.raises(SSRFError):
        validate_outbound_url("https://127.0.0.1/admin", demo_mode=False)

    with pytest.raises(SSRFError):
        validate_outbound_url("https://169.254.169.254/latest/meta-data/", demo_mode=True)

    with pytest.raises(SSRFError):
        validate_outbound_url("http://example.com/webhook", demo_mode=False)
