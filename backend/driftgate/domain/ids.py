import os
import time
import uuid


def uuid7() -> uuid.UUID:
    """Generate a time-ordered UUIDv7 per RFC 9562 (Python 3.11+ compatible)."""
    ms = time.time_ns() // 1_000_000
    rand = os.urandom(10)
    rand_a = int.from_bytes(rand[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand[2:], "big") & 0x3FFFFFFFFFFFFFFF

    val = (ms & 0xFFFFFFFFFFFF) << 80
    val |= 0x7 << 76  # version 7
    val |= rand_a << 64
    val |= 0b10 << 62  # RFC 4122/9562 variant
    val |= rand_b
    return uuid.UUID(int=val)
