"""What calls return."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .errors import TransportError, UsageError


@dataclass(frozen=True)
class ResponseMeta:
    """What the response said besides its body."""

    status: int = 200
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")

    @property
    def request_id(self) -> str | None:
        return self.headers.get("x-request-id")

    @property
    def replayed(self) -> bool:
        """Whether this is the stored answer of an earlier call with the same key."""
        return self.headers.get("idempotent-replayed") == "true"


class Record(dict[str, Any]):
    """A JSON object whose fields can also be read as attributes.

    ``record.sku`` is ``record["sku"]``. A field named like a ``dict`` method (``items``,
    ``keys``…) is only reachable with brackets. ``record.etag`` is the response's ``ETag``
    when the object has no field of that name.
    """

    def __init__(self, data: Mapping[str, Any] | None = None, meta: ResponseMeta | None = None):
        super().__init__(data or {})
        object.__setattr__(self, "_meta", meta or ResponseMeta())

    def __getattr__(self, name: str) -> Any:
        if name in self:
            return self[name]
        if name in ("etag", "response_meta"):
            meta: ResponseMeta = object.__getattribute__(self, "_meta")
            return meta.etag if name == "etag" else meta
        raise AttributeError(name)

    def __dir__(self) -> list[str]:
        return sorted({*super().__dir__(), *(key for key in self if key.isidentifier())})


def decode_json(content: bytes, meta: ResponseMeta) -> Any:
    """Parses a body. Decimal numbers stay exact: money never goes through ``float``."""
    try:
        value = json.loads(content, parse_float=Decimal, object_hook=Record)
    except (ValueError, RecursionError) as error:
        raise TransportError("the server answered invalid JSON") from error
    if isinstance(value, Record):
        object.__setattr__(value, "_meta", meta)
    return value


_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')


def safe_filename(disposition: str | None) -> str:
    """A file name from ``Content-Disposition`` that cannot escape its directory."""
    name = ""
    if disposition:
        extended = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", disposition, re.IGNORECASE)
        plain = re.search(r'filename\s*=\s*(?:"([^"]*)"|([^;]+))', disposition, re.IGNORECASE)
        if extended:
            name = unquote(extended.group(1).strip())
        elif plain:
            name = (plain.group(1) or plain.group(2) or "").strip()
    name = _UNSAFE.sub("_", name).strip(" .")[:200]
    return name or "download"


@dataclass(frozen=True)
class Download:
    """A file the API returned."""

    content: bytes = field(repr=False)
    content_type: str
    filename: str
    meta: ResponseMeta = field(default_factory=ResponseMeta)

    def save(self, path: str | Path | None = None, *, overwrite: bool = False) -> Path:
        """Writes the file. ``path`` may be a directory; the current one by default."""
        target = Path(path) if path is not None else Path.cwd()
        if target.is_dir():
            target = target / self.filename
        try:
            with target.open("wb" if overwrite else "xb") as handle:
                handle.write(self.content)
        except FileExistsError as error:
            raise UsageError(f"{target} already exists (pass overwrite=True)") from error
        return target
