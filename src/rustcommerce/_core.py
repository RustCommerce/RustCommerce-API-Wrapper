"""What both clients share: configuration, the API description, and the flows of a call."""

from __future__ import annotations

import contextvars
import inspect
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import _engine
from ._cache import FRESH_SECONDS, JUST_FETCHED_SECONDS, Cached, SpecCache
from ._effects import Flow
from ._http import Request, Response, check_base_url, encode_json, encode_segment
from ._spec import Catalog, Document, Node, Operation, Param
from .auth.base import Auth
from .errors import (
    ApiError,
    RustCommerceError,
    TransportError,
    UnknownOperation,
    UsageError,
    WriteRefused,
    error_from_response,
)

SPEC_PATH = "/api/v1/spec"
PUBLIC_SPEC_PATH = "/api/v1/openapi.json"


class Core:
    def __init__(
        self,
        base_url: str,
        auth: Auth | None,
        *,
        spec: str | Path | Mapping[str, Any] | None,
        storefront_id: object | None,
        protected: bool,
        cache_dir: str | Path | None,
    ) -> None:
        self.base_url = check_base_url(base_url)
        self.auth = auth
        self.storefront_id = None if storefront_id is None else str(storefront_id)
        self.protected = protected
        self.catalog: Catalog | None = None
        self._fetched_at = 0.0
        self._writes: contextvars.ContextVar[bool] = contextvars.ContextVar("writes", default=False)
        self._pinned = spec is not None
        if spec is not None:
            if isinstance(spec, Mapping):
                self.catalog = Catalog(Document(spec))
            else:
                self.catalog = Catalog(Document.parse(Path(spec).read_bytes()))
        identity = auth.identity if auth else "anonymous"
        self.cache = SpecCache(
            self.base_url, identity, Path(cache_dir) if cache_dir else None
        )

    @contextmanager
    def allow_writes(self) -> Iterator[None]:
        token = self._writes.set(True)
        try:
            yield
        finally:
            self._writes.reset(token)

    def guard(self, method: str) -> None:
        # The method decides whether something changes, never the name of the operation.
        if self.protected and method != "GET" and not self._writes.get():
            raise WriteRefused("this client is protected: wrap the change in allow_writes()")

    # -- the API description -------------------------------------------------

    def load(self, *, force: bool = False) -> Flow[Catalog]:
        """The catalog, from memory, disk or the server, in that order of preference."""
        if self.catalog is not None and (not force or self._pinned):
            return self.catalog
        cached = self.cache.load()
        if cached and not force and time.time() - cached.fetched_at < FRESH_SECONDS:
            return self._use(cached)
        headers = {"accept": "application/json"}
        if cached and cached.etag:
            headers["if-none-match"] = cached.etag
        # Without a credential only the public description can be read.
        path = SPEC_PATH if self.auth else PUBLIC_SPEC_PATH
        try:
            response: Response = yield from _engine.send(
                Request("GET", path, headers=headers),
                self.base_url,
                self.auth,
            )
        except TransportError:
            if cached:
                return self._use(cached)
            raise
        if response.status == 304 and cached:
            fresh = Cached(cached.spec, cached.etag, time.time())
        elif response.ok:
            fresh = Cached(response.content, response.headers.get("etag"), time.time())
        elif cached and (response.status == 429 or response.status >= 500):
            return self._use(cached)
        else:
            # A refusal (401, 403) is never papered over with an old copy.
            raise error_from_response(response.status, response.headers, response.content)
        catalog = self._use(fresh)
        self.cache.save(fresh)
        return catalog

    def _use(self, cached: Cached) -> Catalog:
        self.catalog = Catalog(Document.parse(cached.spec))
        self._fetched_at = cached.fetched_at
        return self.catalog

    def find(self, parts: tuple[str, ...]) -> Flow[Operation]:
        """The operation named by a chain such as ``("products", "images", "create")``."""
        catalog = yield from self.load()
        operation = catalog.operation(parts)
        if operation is None and time.time() - self._fetched_at > JUST_FETCHED_SECONDS:
            # The server may have gained it since the copy was made.
            catalog = yield from self.load(force=True)
            operation = catalog.operation(parts)
        if operation is None:
            raise self.unknown(parts)
        return operation

    def unknown(self, parts: tuple[str, ...]) -> UnknownOperation:
        node: Node | None = None
        depth = len(parts)
        while node is None and depth > 0 and self.catalog:
            depth -= 1
            node = self.catalog.node(parts[:depth])
        offered = ", ".join(node.names()) if node else ""
        where = ".".join(parts[:depth]) or "the client"
        return UnknownOperation(
            f"no operation {'.'.join(parts)!r} for this account. {where} offers: {offered}"
        )

    # -- calls ---------------------------------------------------------------

    def prepare(
        self, operation: Operation, args: Sequence[object], kwargs: Mapping[str, Any]
    ) -> Flow[tuple[_engine.Call, Request]]:
        """Checks the arguments, translates a name into an id, and builds the request."""
        call = _engine.Call(operation, args, kwargs, storefront_id=self.storefront_id)
        self.guard(operation.method)
        yield from self._translate(call)
        return call, call.request()

    def perform(self, request: Request, timeout: float | None = None) -> Flow[Any]:
        response = yield from _engine.send(request, self.base_url, self.auth, timeout)
        return _engine.decode(response)

    def perform_page(
        self, request: Request, page: int, per_page: int, timeout: float | None
    ) -> Flow[tuple[list[Any], int | None]]:
        query = tuple((k, v) for k, v in request.query if k not in ("page", "per_page"))
        paged = Request(
            request.method,
            request.path,
            query=(*query, ("page", str(page)), ("per_page", str(per_page))),
            headers=request.headers,
        )
        response = yield from _engine.send(paged, self.base_url, self.auth, timeout)
        items = _engine.decode(response)
        if not isinstance(items, list):
            raise RustCommerceError("the server did not answer a list")
        total = response.headers.get("x-total-count", "").strip()
        return items, int(total) if total.isdigit() else None

    def _translate(self, call: _engine.Call) -> Flow[None]:
        """Takes a SKU or a reference where the first path parameter wants an id."""
        lookup = call.operation.lookup
        if lookup is None or not call.path_args:
            return
        value = str(call.path_args[0])
        if not value or is_id(value):
            return
        if len(value) > 200 or any(ord(c) < 32 for c in value):
            raise UsageError(f"this value cannot be looked up: {value!r}")
        if lookup.in_query:
            request = Request("GET", lookup.path, query=((lookup.name, value),))
        else:
            path = lookup.path.replace("{" + lookup.name + "}", encode_segment(value))
            request = Request("GET", path)
        answer = yield from self.perform(request)
        found = answer.get("id") if isinstance(answer, dict) else None
        if not isinstance(found, str | int) or not is_id(str(found)):
            raise RustCommerceError(f"the lookup of {value!r} answered no identifier")
        call.path_args[0] = found

    def raw(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, object] | None,
        json_body: Any,
        headers: Mapping[str, str] | None,
    ) -> Flow[Any]:
        """Any call under ``/api/v1``, whether the description names it or not."""
        import uuid

        method = method.upper()
        if not path.startswith("/api/v1/"):
            raise UsageError("the path must start with /api/v1/")
        self.guard(method)
        sent = {k.lower(): v for k, v in (headers or {}).items()}
        content = None
        if json_body is not None:
            content = encode_json(json_body)
            sent.setdefault("content-type", "application/json")
        if _engine.takes_idempotency_key(method, path):
            sent.setdefault("idempotency-key", str(uuid.uuid4()))
        query = tuple(
            (name, _engine._query_text(value))
            for name, value in (params or {}).items()
            if value is not None
        )
        return (
            yield from self.perform(
                Request(method, path, query=query, headers=sent, content=content)
            )
        )


def is_id(value: str) -> bool:
    """A UUID or a number."""
    if value.isascii() and value.isdigit():
        return True
    digits = value.replace("-", "")
    return (
        len(value) in (32, 36)
        and len(digits) == 32
        and all(c in "0123456789abcdefABCDEF" for c in digits)
    )


def _annotation(schema: Mapping[str, Any]) -> type:
    declared = schema.get("type")
    if isinstance(declared, list):
        declared = next((kind for kind in declared if kind != "null"), None)
    return {
        "string": str,
        "integer": int,
        "number": float,
        "boolean": bool,
        "array": list,
        "object": dict,
    }.get(str(declared), object)


def describe(operation: Operation) -> tuple[inspect.Signature, str]:
    """The signature and documentation ``help()`` shows, from the description."""
    parameters: list[inspect.Parameter] = []
    lines = [operation.summary or operation.name, "", f"{operation.method} {operation.path}"]
    if operation.permission:
        lines.append(f"Permission: {operation.permission}")
    if operation.deprecated:
        lines.append("Deprecated.")
    seen: set[str] = set()

    def add(param: Param, kind: inspect._ParameterKind, required: bool) -> None:
        if param.python in seen or not param.python.isidentifier():
            return
        seen.add(param.python)
        parameters.append(
            inspect.Parameter(
                param.python,
                kind,
                default=inspect.Parameter.empty if required else None,
                annotation=_annotation(param.schema),
            )
        )
        if param.description:
            lines.append(f"  {param.python}: {param.description}")

    for param in operation.path_params:
        add(param, inspect.Parameter.POSITIONAL_OR_KEYWORD, True)
    for param in (*operation.query_params, *operation.header_params):
        add(param, inspect.Parameter.KEYWORD_ONLY, param.required)
    if operation.body:
        for param in operation.body.fields:
            add(param, inspect.Parameter.KEYWORD_ONLY, param.required)
    if operation.description and operation.description != operation.summary:
        lines += ["", operation.description]
    return inspect.Signature(parameters), "\n".join(lines)


__all__ = ["ApiError", "Core", "describe", "is_id"]
