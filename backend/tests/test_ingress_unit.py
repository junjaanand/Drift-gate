import hashlib
import time

import pytest
from pydantic import ValidationError

from driftgate.domain.dedup import extract_dedup_and_type
from driftgate.domain.hmac import SignatureError, build_signature_header, verify_hmac_signature
from driftgate.domain.ids import uuid7
from driftgate.domain.models import PaymentSucceeded


def test_uuid7_is_monotonic_and_v7() -> None:
    first = uuid7()
    time.sleep(0.002)
    second = uuid7()
    assert first.version == 7
    assert second.version == 7
    assert first < second


def test_hmac_exact_raw_bytes_and_window() -> None:
    secret = "payflow_test_secret"
    raw = b'{"id":"evt_1","amount":1250}'
    now = 1_700_000_000
    header = build_signature_header(secret, raw, timestamp=now)

    assert verify_hmac_signature(secret=secret, header=header, raw_body=raw, now_ts=now) == now

    # Re-serialized JSON with whitespace must fail HMAC
    altered = b'{"id": "evt_1", "amount": 1250}'
    with pytest.raises(SignatureError):
        verify_hmac_signature(secret=secret, header=header, raw_body=altered, now_ts=now)

    # Expired timestamp (> 300s) must fail
    with pytest.raises(SignatureError):
        verify_hmac_signature(secret=secret, header=header, raw_body=raw, now_ts=now + 301)

    # Wrong secret must fail
    with pytest.raises(SignatureError):
        verify_hmac_signature(secret="wrong", header=header, raw_body=raw, now_ts=now)


def test_fernet_secret_roundtrip() -> None:
    try:
        from driftgate.adapters.pg.secrets import decrypt_secret, encrypt_secret

        key = "unit-test-master-secret"
        enc = encrypt_secret("whsec_12345", key)
    except ImportError as exc:
        pytest.skip(f"Local OS policy blocked native cryptography DLL: {exc}")
    assert enc != "whsec_12345"
    assert decrypt_secret(enc, key) == "whsec_12345"


def test_extract_dedup_and_unparseable_fallback() -> None:
    valid = b'{"id":"evt_99","type":"payment.succeeded"}'
    dedup, ext_id, evt_type = extract_dedup_and_type(valid)
    assert dedup == "evt_99"
    assert ext_id == "evt_99"
    assert evt_type == "payment.succeeded"

    broken = b"{not-valid-json"
    dedup2, ext_id2, evt_type2 = extract_dedup_and_type(broken)
    assert dedup2 == hashlib.sha256(broken).hexdigest()
    assert ext_id2 is None
    assert evt_type2 is None


def test_canonical_payment_validation() -> None:
    ok = PaymentSucceeded(
        id="evt_1",
        charge_id="ch_1",
        amount_cents=4999,
        currency="USD",
        customer_id="cus_1",
        status="succeeded",
        occurred_at="2026-12-02T12:00:00Z",
    )
    assert ok.amount_cents == 4999

    with pytest.raises(ValidationError):
        PaymentSucceeded(
            id="evt_1",
            charge_id="ch_1",
            amount_cents=0,
            currency="USD",
            customer_id="cus_1",
            status="succeeded",
            occurred_at="2026-12-02T12:00:00Z",
        )
