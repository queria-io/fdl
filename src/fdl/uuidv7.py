"""UUIDv7 generation and UUID helpers (RFC 9562)."""

from __future__ import annotations

import os
import threading
import time
import uuid

_LOCK = threading.Lock()
_LAST_MS = 0
_SEQ = 0


def now_v7() -> uuid.UUID:
    """Generate a monotonic UUIDv7."""
    global _LAST_MS, _SEQ
    with _LOCK:
        ms = time.time_ns() // 1_000_000
        if ms > _LAST_MS:
            _LAST_MS = ms
            _SEQ = int.from_bytes(os.urandom(2), "big") & 0x0FFF
        else:
            _SEQ = (_SEQ + 1) & 0x0FFF
            if _SEQ == 0:
                _LAST_MS += 1
            ms = _LAST_MS
        rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
        value = (
            ((ms & ((1 << 48) - 1)) << 80)
            | (0x7 << 76)
            | (_SEQ << 64)
            | (0x2 << 62)
            | rand_b
        )
        return uuid.UUID(int=value)


def parse_uuid(value: str) -> uuid.UUID:
    """Parse a standard UUID string or raise ValueError."""
    return uuid.UUID(value)


def uuid5(namespace: uuid.UUID, name: str) -> uuid.UUID:
    """Deterministic UUIDv5 helper."""
    return uuid.uuid5(namespace, name)
