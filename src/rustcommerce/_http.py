"""Requests and responses as plain data, and the rules that keep them on the configured host.

The engine never builds an absolute URL: it hands a checked path to a transport, which
sends it to *its* base address. A hostile description or value can therefore never send a
call, or its credential, somewhere else.
"""

from __future__ import annotations

import datetime
import decimal
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import quote, urlsplit

from .errors import UsageError

MAX_PATH_LENGTH = 2048


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    query: tuple[tuple[str, str], ...] = ()
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    content: bytes | None = field(default=None, repr=False)
    form: Mapping[str, str] | None = field(default=None, repr=False)
    files: tuple[tuple[str, tuple[str, bytes, str]], ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        check_path(self.path)

    def with_headers(self, extra: Mapping[str, str]) -> Request:
        return replace(self, headers={**self.headers, **extra})


@dataclass(frozen=True)
class Response:
    status: int
    #: Header names are lower case.
    headers: Mapping[str, str]
    content: bytes = field(default=b"", repr=False)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


def check_path(path: str, *, template: bool = False) -> None:
    """Refuses a path that could leave the API or change where it points."""
    lower = path.lower()
    problem = (
        not path.startswith("/")
        or len(path) > MAX_PATH_LENGTH
        or "//" in path
        or ".." in path
        or "\\" in path
        or "." in path.split("/")
        or "?" in path
        or "#" in path
        or " " in path
        or any(ord(c) < 32 or ord(c) == 127 for c in path)
        or any(code in lower for code in ("%2e", "%2f", "%5c"))
        or (not template and ("{" in path or "}" in path))
    )
    if problem:
        raise UsageError(f"invalid API path: {path!r}")


def encode_segment(value: object) -> str:
    """Percent-encodes a value that fills a ``{param}`` of a path."""
    text = str(value)
    if (
        not text
        or text == "."
        or ".." in text
        or "/" in text
        or "\\" in text
        or any(ord(c) < 32 or ord(c) == 127 for c in text)
    ):
        raise UsageError(f"this value cannot be part of a path: {text!r}")
    return quote(text, safe="")


def check_base_url(url: str) -> str:
    """The base address, normalised. HTTPS, except to this machine."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    local = host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise UsageError("the address must be https:// (http:// is accepted for localhost only)")
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        raise UsageError("the address must be a scheme, a host and a port, nothing else")
    if parts.path not in ("", "/"):
        raise UsageError("the address must not have a path")
    return f"{parts.scheme}://{parts.netloc}"


def encode_json(value: Any) -> bytes:
    """A JSON body. A ``Decimal`` is written as the exact number, never through ``float``;
    dates and identifiers as strings."""
    numbers: dict[str, str] = {}
    mark = uuid.uuid4().hex

    def default(item: Any) -> Any:
        if isinstance(item, decimal.Decimal):
            if not item.is_finite():
                raise UsageError("only a finite number can be sent")
            token = f"{mark}:{len(numbers)}"
            numbers[token] = format(item, "f")
            return token
        if isinstance(item, uuid.UUID):
            return str(item)
        if isinstance(item, datetime.datetime | datetime.date):
            return item.isoformat()
        raise TypeError(f"{type(item).__name__} cannot be sent as JSON")

    text = json.dumps(value, default=default, allow_nan=False)
    for token, number in numbers.items():
        text = text.replace(f'"{token}"', number)
    return text.encode()
