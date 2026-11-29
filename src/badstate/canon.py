"""Canonical JSON and digests. Two equal values have one digest on every machine."""

import hashlib
import json
import secrets
import time
from typing import Any


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(value: Any) -> str:
    return sha256(canonical(value))


def new_id() -> str:
    """A time-ordered identifier for an attempt."""
    return f"{int(time.time() * 1000):012x}-{secrets.token_hex(5)}"
