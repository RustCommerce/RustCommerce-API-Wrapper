"""The canonical JSON of a document and its fingerprint, byte for byte as ``rcom`` writes them.

``rcom`` and this library compare a product with the server through the same fingerprint, so a
catalog pushed by one is "unchanged" for the other. The reference is serde_json: keys sorted at
every depth, no whitespace, UTF-8 text left as it is, and its own way of writing numbers.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

#: Fields the client adds itself: they are not part of the content.
META_FIELDS = ("source_hash", "on_drift")


def _number(value: float) -> str:
    if not math.isfinite(value):
        return "null"
    text = repr(value)
    sign = "-" if text.startswith("-") else ""
    digits_tuple = Decimal(text).as_tuple()
    digits = "".join(map(str, digits_tuple.digits))
    exponent = int(digits_tuple.exponent) + len(digits) - 1
    digits = digits.rstrip("0") or "0"
    if digits == "0":
        return f"{sign}0.0"
    if exponent < -5 or exponent > 15:
        mantissa = digits[0] + (f".{digits[1:]}" if len(digits) > 1 else "")
        return f"{sign}{mantissa}e{exponent:+d}"
    if exponent < 0:
        return f"{sign}0.{'0' * (-exponent - 1)}{digits}"
    whole = digits[: exponent + 1].ljust(exponent + 1, "0")
    return f"{sign}{whole}.{digits[exponent + 1 :] or '0'}"


def canonical_json(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(int(value))
    if isinstance(value, float):
        return _number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, Mapping):
        inner = ",".join(
            f"{canonical_json(key)}:{canonical_json(value[key])}" for key in sorted(value)
        )
        return "{" + inner + "}"
    if isinstance(value, list | tuple):
        return "[" + ",".join(canonical_json(item) for item in value) + "]"
    raise TypeError(f"not a JSON value: {type(value).__name__}")


def sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def source_hash(document: Mapping[str, Any]) -> str:
    """The fingerprint of a document, ignoring the fields the client adds itself."""
    content = {key: value for key, value in document.items() if key not in META_FIELDS}
    return "v1:sha256:" + sha256_hex(canonical_json(content).encode("utf-8"))
