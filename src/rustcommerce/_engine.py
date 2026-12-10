"""Turns a Python call into a request, sends it with retries, and decodes the answer."""

from __future__ import annotations

import io
import mimetypes
import random
import uuid
import warnings
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from ._effects import Flow, Send, Sleep
from ._http import Request, Response, encode_json, encode_segment
from ._spec import CALL_OPTIONS, Body, Operation, Param
from .auth.base import Auth
from .errors import TransportError, UsageError, error_from_response
from .types import Download, ResponseMeta, decode_json, safe_filename

MAX_ATTEMPTS = 3
BASE_DELAY = 0.5
MAX_DELAY = 8.0
MAX_RETRY_AFTER = 30.0
PAGE_SIZE = 100
MAX_PAGES = 1000
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


class ApiDeprecationWarning(UserWarning):
    """The server says an operation is going away."""


def takes_idempotency_key(method: str, path: str) -> bool:
    """The routes for which the server remembers a key (``api_guards.rs``)."""
    excluded = (
        path.startswith(("/api/v1/auth/", "/api/v1/webhooks/"))
        or "/download" in path
        or path.endswith(("/export", "/pdf", "/fec"))
    )
    return method in ("POST", "PATCH", "DELETE") and not excluded


def _query_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list | tuple):
        return ",".join(_query_text(item) for item in value)
    if isinstance(value, dict):
        return encode_json(value).decode()
    return str(value)


def _file_part(name: str, value: object) -> tuple[str, tuple[str, bytes, str]] | None:
    """A file part, or ``None`` when the value is an ordinary text field."""
    filename = name
    if isinstance(value, Path):
        filename = value.name
        if value.stat().st_size > MAX_UPLOAD_BYTES:
            raise UsageError(f"{filename} is larger than the 25 MiB upload limit")
        data = value.read_bytes()
    elif isinstance(value, bytes):
        data = value
    elif isinstance(value, io.IOBase) or hasattr(value, "read"):
        data = value.read()
        filename = Path(str(getattr(value, "name", name))).name
        if not isinstance(data, bytes):
            raise UsageError(f"open the file given as {name!r} in binary mode")
    else:
        return None
    if len(data) > MAX_UPLOAD_BYTES:
        raise UsageError(f"{filename} is larger than the 25 MiB upload limit")
    return name, (filename, data, mimetypes.guess_type(filename)[0] or "application/octet-stream")


class Call:
    """The arguments of one call, sorted by where they go."""

    def __init__(
        self,
        operation: Operation,
        args: Sequence[object],
        kwargs: Mapping[str, Any],
        *,
        storefront_id: str | None = None,
    ) -> None:
        self.operation = operation
        self.options = {key: kwargs[key] for key in CALL_OPTIONS if key in kwargs}
        rest = {key: value for key, value in kwargs.items() if key not in CALL_OPTIONS}

        if len(args) > len(operation.path_params):
            raise TypeError(
                f"{operation.name}() takes {len(operation.path_params)} positional argument(s)"
            )
        self.path_args: list[object] = list(args)
        for param in operation.path_params[len(args) :]:
            if param.python not in rest:
                raise TypeError(f"{operation.name}() is missing the argument {param.python!r}")
            self.path_args.append(rest.pop(param.python))

        self.query = self._take(operation.query_params, rest)
        self.headers = self._take(operation.header_params, rest)
        if storefront_id is not None:
            for param in operation.header_params:
                if param.name.lower() == "x-storefront-id":
                    self.headers.setdefault(param.name, storefront_id)
        self.fields = self._body_fields(operation.body, rest)

    def _take(self, params: Sequence[Param], rest: dict[str, Any]) -> dict[str, str]:
        taken: dict[str, str] = {}
        for param in params:
            value = rest.pop(param.python, None)
            if value is not None:
                taken[param.name] = _query_text(value)
            elif param.required and param.name.lower() not in ("x-storefront-id",):
                raise TypeError(
                    f"{self.operation.name}() is missing the argument {param.python!r}"
                )
        return taken

    def _body_fields(self, body: Body | None, rest: dict[str, Any]) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        if body is not None:
            known = {field.python: field.name for field in body.fields}
            for key in list(rest):
                if key in known:
                    fields[known[key]] = rest.pop(key)
                elif body.open:
                    fields[key] = rest.pop(key)
        if rest:
            raise TypeError(
                f"{self.operation.name}() got an unexpected argument {next(iter(rest))!r}"
            )
        return fields

    def request(self) -> Request:
        """The request, complete but for the credential."""
        operation = self.operation
        path = operation.path
        for param, value in zip(operation.path_params, self.path_args, strict=True):
            path = path.replace("{" + param.name + "}", encode_segment(value), 1)
        headers = {name.lower(): value for name, value in self.headers.items()}
        for value in headers.values():
            if any(c in value for c in "\r\n\0"):
                raise UsageError("a header value cannot contain a line break")

        content: bytes | None = None
        form: dict[str, str] | None = None
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        body = operation.body
        json_body = self.options.get("json_body")
        if body is not None and body.multipart:
            form = {}
            for name, value in {**(json_body or {}), **self.fields}.items():
                part = _file_part(name, value)
                if part:
                    files.append(part)
                elif value is not None:
                    form[name] = _query_text(value)
        elif body is not None:
            content = self._encode(body, json_body)
            if content is not None:
                headers["content-type"] = body.content_type
        elif json_body is not None:
            raise TypeError(f"{operation.name}() takes no body")

        key = self.options.get("idempotency_key")
        if key is None and form is None and takes_idempotency_key(operation.method, operation.path):
            key = str(uuid.uuid4())
        if key is not None:
            headers["idempotency-key"] = str(key)
        return Request(
            operation.method,
            path,
            query=tuple(self.query.items()),
            headers=headers,
            content=content,
            form=form,
            files=tuple(files),
        )

    def _encode(self, body: Body, json_body: Any) -> bytes | None:
        if isinstance(json_body, str | bytes) and body.content_type != "application/json":
            return json_body.encode() if isinstance(json_body, str) else json_body
        value = json_body
        if self.fields:
            if value is not None and not isinstance(value, Mapping):
                raise TypeError("keyword fields cannot be added to a json_body that is a list")
            value = {**(value or {}), **self.fields}
        if value is None and body.required:
            value = {}
        if value is None:
            return None
        if isinstance(value, Mapping):
            missing = [f.python for f in body.fields if f.required and f.name not in value]
            if missing:
                raise TypeError(f"{self.operation.name}() is missing {', '.join(missing)}")
        if isinstance(value, Mapping):
            # A field the description declares as text takes a Decimal as text.
            text = {f.name for f in body.fields if f.schema.get("type") == "string"}
            value = {
                name: str(item) if name in text and isinstance(item, Decimal) else item
                for name, item in value.items()
            }
        # JSON is valid YAML, so this also serves the routes that read YAML.
        return encode_json(value)


def retry_delay(attempt: int, retry_after: str | None) -> float:
    if retry_after and retry_after.strip().isdigit():
        return min(float(retry_after), MAX_RETRY_AFTER)
    delay: float = min(BASE_DELAY * 2**attempt, MAX_DELAY)
    return delay * (1 + random.random() / 4)  # noqa: S311  (spreading, not a secret)


def send(
    request: Request,
    base_url: str,
    auth: Auth | None,
    timeout: float | None = None,
) -> Flow[Response]:
    """Sends with retries and one renewal. Every attempt is signed anew.

    ``429`` was turned away before running, so any request is retried. ``502``-``504`` and
    network failures may have run, so only a ``GET`` or a keyed request is. Uploads never are.
    """
    safe = request.method == "GET" or "idempotency-key" in request.headers
    upload = request.form is not None or bool(request.files)
    attempt, renewed = 0, False
    while True:
        signed = request
        if auth is not None:
            signed = yield from auth.authorize(request, base_url)
        last = upload or attempt + 1 >= MAX_ATTEMPTS
        try:
            response: Response = yield Send(signed, timeout)
        except TransportError:
            if last or not safe:
                raise
            yield Sleep(retry_delay(attempt, None))
            attempt += 1
            continue
        if response.status == 401 and auth is not None and not renewed:
            auth.forget()
            renewed = True
            continue
        retryable = response.status == 429 or (response.status in (502, 503, 504) and safe)
        if retryable and not last:
            yield Sleep(retry_delay(attempt, response.headers.get("retry-after")))
            attempt += 1
            continue
        return response


def decode(response: Response) -> Any:
    """The value a successful answer stands for; raises on a refusal."""
    if not response.ok:
        raise error_from_response(response.status, response.headers, response.content)
    meta = ResponseMeta(response.status, response.headers)
    if response.headers.get("deprecation"):
        sunset = response.headers.get("sunset")
        warnings.warn(
            "this API operation is deprecated" + (f"; it ends on {sunset}" if sunset else ""),
            ApiDeprecationWarning,
            stacklevel=2,
        )
    if response.status == 204 or not response.content:
        return None
    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    disposition = response.headers.get("content-disposition")
    attachment = (disposition or "").lower().startswith("attachment")
    if not attachment:
        if content_type == "application/json" or content_type.endswith("+json"):
            return decode_json(response.content, meta)
        if content_type.startswith("text/") or content_type.endswith(("yaml", "xml")):
            return response.content.decode("utf-8", errors="replace")
    return Download(response.content, content_type, safe_filename(disposition), meta)
