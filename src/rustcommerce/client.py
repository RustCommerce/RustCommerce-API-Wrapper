"""``Client`` and ``AsyncClient``: the same surface, resolved from the API description."""

from __future__ import annotations

import asyncio
import os
import socket
import ssl
import threading
import time
from collections.abc import AsyncIterator, Generator, Iterator, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Generic, TypeVar

import httpx

from ._core import Core, describe
from ._effects import Flow, Locked, Send, Sleep
from ._engine import MAX_PAGES, PAGE_SIZE
from ._http import Request, Response
from ._spec import Node, Operation
from ._version import __version__
from .auth.base import Auth
from .errors import TransportError, UsageError

T = TypeVar("T")
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
USER_AGENT = f"rustcommerce-python/{__version__}"


def _verify(ca_file: str | Path | None, strict: bool = True) -> ssl.SSLContext:
    """TLS verification cannot be switched off; a private authority can be added."""
    context = ssl.create_default_context()
    if ca_file is not None:
        context.load_verify_locations(cafile=str(ca_file))
    if not strict:
        # Python 3.13 checks that certificates are well formed (RFC 5280). Only that is
        # relaxed: the chain, the dates and the server's name are still verified.
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


def _url_from_env(base_url: str | None) -> str:
    url = base_url or os.environ.get("RUSTCOMMERCE_URL")
    if not url:
        raise UsageError("give the server address, or set RUSTCOMMERCE_URL")
    return url


def _arguments(core: Core, request: Request, timeout: float | None) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "method": request.method,
        "url": core.base_url + request.path,
        "headers": {"user-agent": USER_AGENT, "x-client": USER_AGENT, **request.headers},
    }
    if request.query:
        arguments["params"] = list(request.query)
    if request.files or request.form is not None:
        arguments["files"] = list(request.files) or [
            (name, (None, value)) for name, value in (request.form or {}).items()
        ]
        if request.files:
            arguments["data"] = dict(request.form or {})
    elif request.content is not None:
        arguments["content"] = request.content
    if timeout is not None:
        arguments["timeout"] = timeout
    return arguments


def _failure(error: httpx.HTTPError) -> TransportError:
    """Says *why* a request got no answer, without quoting the address or anything sent."""
    causes: list[BaseException] = []
    seen: BaseException | None = error
    while seen is not None and seen not in causes:
        causes.append(seen)
        seen = seen.__cause__ or seen.__context__
    for cause in causes:
        if isinstance(cause, ssl.SSLCertVerificationError):
            detail = getattr(cause, "verify_message", None) or "verification failed"
            if "key usage" in detail:
                # Python 3.13 checks certificates strictly: an old authority can fail.
                advice = (
                    "the authority's certificate lacks the keyCertSign key usage: "
                    "issue it again with it, or relax that check (strict_tls=False)"
                )
            else:
                advice = "if its authority is private, give it with ca_file="
            return TransportError(f"the server's certificate is not accepted ({detail}); {advice}")
        if isinstance(cause, socket.gaierror):
            return TransportError("the server's name cannot be resolved")
        if isinstance(cause, ConnectionRefusedError):
            return TransportError("the server refused the connection")
        if isinstance(cause, TimeoutError | httpx.TimeoutException):
            return TransportError("the server did not answer in time")
        if isinstance(cause, ssl.SSLError):
            return TransportError(f"the secure connection failed ({cause.reason or 'TLS'})")
    return TransportError(f"the request failed ({type(error).__name__})")


def _too_large() -> TransportError:
    return TransportError("the answer is larger than this client accepts")


# -- synchronous --------------------------------------------------------------


class Page(Generic[T]):
    """One page of a list. Iterating reads this page and every following one.

    ``page.items`` is this page alone, ``page.total`` the server's count when it gives one.
    """

    def __init__(
        self,
        client: Client,
        request: Request,
        per_page: int,
        timeout: float | None,
        number: int,
        seen: int,
        items: list[T],
        total: int | None,
    ) -> None:
        self._client = client
        self._request = request
        self._per_page = per_page
        self._timeout = timeout
        self.number = number
        self._seen = seen
        self.items = items
        self.total = total

    @property
    def has_next(self) -> bool:
        # A short page does not mean the end: some routes cap the size.
        read = self._seen + len(self.items)
        return bool(self.items) and self.number < MAX_PAGES and (
            self.total is None or read < self.total
        )

    def next_page(self) -> Page[T] | None:
        if not self.has_next:
            return None
        items, total = self._client._run(
            self._client._core.perform_page(
                self._request, self.number + 1, self._per_page, self._timeout
            )
        )
        return Page(
            self._client,
            self._request,
            self._per_page,
            self._timeout,
            self.number + 1,
            self._seen + len(self.items),
            items,
            total,
        )

    def pages(self) -> Iterator[Page[T]]:
        page: Page[T] | None = self
        while page is not None:
            yield page
            page = page.next_page()

    def __iter__(self) -> Iterator[T]:
        for page in self.pages():
            yield from page.items

    def all(self) -> list[T]:
        return list(self)

    def first(self) -> T | None:
        return self.items[0] if self.items else None

    def __repr__(self) -> str:
        return f"Page(number={self.number}, items={len(self.items)}, total={self.total})"


class Resource:
    """A group of operations, or one operation, named by attributes."""

    def __init__(self, client: Client, parts: tuple[str, ...]) -> None:
        self._client = client
        self._parts = parts

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return self._client._resolve((*self._parts, name))

    def __dir__(self) -> list[str]:
        node = self._client._catalog_node(self._parts)
        return node.names() if node else []

    def __repr__(self) -> str:
        return f"<resource {'.'.join(self._parts)}>"


class BoundOperation:
    """One operation, ready to call."""

    def __init__(self, client: Client, operation: Operation) -> None:
        self._client = client
        self.operation = operation
        self.__signature__, self.__doc__ = describe(operation)
        self.__name__ = operation.name

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._client._call(self.operation, args, kwargs)

    def __repr__(self) -> str:
        return f"<{self.operation.name}: {self.operation.method} {self.operation.path}>"


class Client:
    """A RustCommerce server, as Python objects.

    >>> with Client("https://shop.example.com", auth=RobotAuth.from_env()) as rc:
    ...     for product in rc.products.list():
    ...         print(product.sku)
    """

    def __init__(
        self,
        base_url: str | None = None,
        *,
        auth: Auth | None = None,
        spec: str | Path | Mapping[str, Any] | None = None,
        storefront_id: object | None = None,
        protected: bool = False,
        ca_file: str | Path | None = None,
        strict_tls: bool = True,
        timeout: float | httpx.Timeout = DEFAULT_TIMEOUT,
        cache_dir: str | Path | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._core = Core(
            _url_from_env(base_url),
            auth,
            spec=spec,
            storefront_id=storefront_id,
            protected=protected,
            cache_dir=cache_dir,
        )
        self._lock = threading.RLock()
        self._http = httpx.Client(
            verify=_verify(ca_file, strict_tls),
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def __repr__(self) -> str:
        return f"Client({self._core.base_url!r})"

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return self._resolve((name,))

    def __dir__(self) -> list[str]:
        node = self._catalog_node(())
        return sorted({*super().__dir__(), *(node.names() if node else [])})

    def resource(self, path: str) -> Any:
        """A resource by name, for one hidden by a method of the client: ``a/b``."""
        return self._resolve(tuple(part.replace("-", "_") for part in path.split("/")))

    def allow_writes(self) -> AbstractContextManager[None]:
        """Lets a ``protected`` client change things inside the block."""
        return self._core.allow_writes()

    def whoami(self) -> Any:
        """Who is calling: a robot's id and scopes, or a person's account."""
        auth = self._core.auth
        return self.request("GET", auth.whoami_path if auth else "/api/v1/me")

    def refresh_spec(self) -> None:
        self._run(self._core.load(force=True))

    def operations(self) -> list[Operation]:
        return list(self._run(self._core.load()).operations)

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, object] | None = None,
        json_body: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        return self._run(
            self._core.raw(
                method, path, params=params, json_body=json_body, headers=headers
            )
        )

    # -- internals -----------------------------------------------------------

    def _catalog_node(self, parts: tuple[str, ...]) -> Node | None:
        return self._run(self._core.load()).node(parts)

    def _resolve(self, parts: tuple[str, ...]) -> Any:
        node = self._catalog_node(parts)
        if node is not None:
            return Resource(self, parts)
        return BoundOperation(self, self._run(self._core.find(parts)))

    def _call(
        self, operation: Operation, args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> Any:
        call, request = self._run(self._core.prepare(operation, args, kwargs))
        timeout = call.options.get("timeout")
        if operation.paginated and "page" not in call.query:
            per_page = int(call.query.get("per_page", PAGE_SIZE))
            items, total = self._run(self._core.perform_page(request, 1, per_page, timeout))
            return Page(self, request, per_page, timeout, 1, 0, items, total)
        return self._run(self._core.perform(request, timeout))

    def _send(self, request: Request, timeout: float | None) -> Response:
        try:
            with self._http.stream(**_arguments(self._core, request, timeout)) as response:
                content = bytearray()
                for chunk in response.iter_bytes():
                    content += chunk
                    if len(content) > MAX_RESPONSE_BYTES:
                        raise _too_large()
                headers = {k.lower(): v for k, v in response.headers.items()}
                return Response(response.status_code, headers, bytes(content))
        except httpx.HTTPError as error:
            # Only the kind of failure: the message could quote a URL with its query.
            raise _failure(error) from error

    def _run(self, flow: Flow[T]) -> T:
        value: Any = None
        failure: BaseException | None = None
        while True:
            try:
                effect = flow.throw(failure) if failure else flow.send(value)
            except StopIteration as done:
                return done.value  # type: ignore[no-any-return]
            value, failure = None, None
            try:
                if isinstance(effect, Send):
                    value = self._send(effect.request, effect.timeout)
                elif isinstance(effect, Sleep):
                    time.sleep(effect.seconds)
                elif isinstance(effect, Locked):
                    with self._lock:
                        value = self._run(effect.flow)
            except BaseException as error:
                failure = error


# -- asynchronous -------------------------------------------------------------


class AsyncPage(Generic[T]):
    """One page of a list. ``async for`` reads this page and every following one."""

    def __init__(
        self,
        client: AsyncClient,
        request: Request,
        per_page: int,
        timeout: float | None,
        number: int,
        seen: int,
        items: list[T],
        total: int | None,
    ) -> None:
        self._client = client
        self._request = request
        self._per_page = per_page
        self._timeout = timeout
        self.number = number
        self._seen = seen
        self.items = items
        self.total = total

    @property
    def has_next(self) -> bool:
        read = self._seen + len(self.items)
        return bool(self.items) and self.number < MAX_PAGES and (
            self.total is None or read < self.total
        )

    async def next_page(self) -> AsyncPage[T] | None:
        if not self.has_next:
            return None
        items, total = await self._client._run(
            self._client._core.perform_page(
                self._request, self.number + 1, self._per_page, self._timeout
            )
        )
        return AsyncPage(
            self._client,
            self._request,
            self._per_page,
            self._timeout,
            self.number + 1,
            self._seen + len(self.items),
            items,
            total,
        )

    async def pages(self) -> AsyncIterator[AsyncPage[T]]:
        page: AsyncPage[T] | None = self
        while page is not None:
            yield page
            page = await page.next_page()

    async def __aiter__(self) -> AsyncIterator[T]:
        async for page in self.pages():
            for item in page.items:
                yield item

    async def all(self) -> list[T]:
        return [item async for item in self]

    def first(self) -> T | None:
        return self.items[0] if self.items else None


class AsyncCall:
    """A pending call: ``await`` it, or ``async for`` over a list."""

    def __init__(
        self,
        client: AsyncClient,
        parts: tuple[str, ...],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> None:
        self._client = client
        self._parts = parts
        self._args = args
        self._kwargs = kwargs

    async def _perform(self) -> Any:
        client, core = self._client, self._client._core
        operation = await client._run(core.find(self._parts))
        call, request = await client._run(core.prepare(operation, self._args, self._kwargs))
        timeout = call.options.get("timeout")
        if operation.paginated and "page" not in call.query:
            per_page = int(call.query.get("per_page", PAGE_SIZE))
            items, total = await client._run(core.perform_page(request, 1, per_page, timeout))
            return AsyncPage(client, request, per_page, timeout, 1, 0, items, total)
        return await client._run(core.perform(request, timeout))

    def __await__(self) -> Generator[Any, None, Any]:
        return self._perform().__await__()

    async def __aiter__(self) -> AsyncIterator[Any]:
        result = await self._perform()
        if isinstance(result, AsyncPage):
            async for item in result:
                yield item
        elif isinstance(result, list):
            for item in result:
                yield item
        else:
            raise TypeError(f"{'.'.join(self._parts)}() does not return a list")


class AsyncResource:
    """Names are only looked up when called, so that attribute access never blocks."""

    def __init__(self, client: AsyncClient, parts: tuple[str, ...]) -> None:
        self._client = client
        self._parts = parts

    def __getattr__(self, name: str) -> AsyncResource:
        if name.startswith("__"):
            raise AttributeError(name)
        return AsyncResource(self._client, (*self._parts, name))

    def __call__(self, *args: Any, **kwargs: Any) -> AsyncCall:
        return AsyncCall(self._client, self._parts, args, kwargs)

    def __dir__(self) -> list[str]:
        catalog = self._client._core.catalog
        node = catalog.node(self._parts) if catalog else None
        return node.names() if node else []

    def __repr__(self) -> str:
        return f"<resource {'.'.join(self._parts)}>"


class AsyncClient:
    """The asynchronous :class:`Client`.

    >>> async with AsyncClient(url, auth=auth) as rc:
    ...     async for product in rc.products.list():
    ...         print(product.sku)
    """

    def __init__(
        self,
        base_url: str | None = None,
        *,
        auth: Auth | None = None,
        spec: str | Path | Mapping[str, Any] | None = None,
        storefront_id: object | None = None,
        protected: bool = False,
        ca_file: str | Path | None = None,
        strict_tls: bool = True,
        timeout: float | httpx.Timeout = DEFAULT_TIMEOUT,
        cache_dir: str | Path | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._core = Core(
            _url_from_env(base_url),
            auth,
            spec=spec,
            storefront_id=storefront_id,
            protected=protected,
            cache_dir=cache_dir,
        )
        self._lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            verify=_verify(ca_file, strict_tls),
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    async def __aenter__(self) -> AsyncClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._http.aclose()

    def __repr__(self) -> str:
        return f"AsyncClient({self._core.base_url!r})"

    def __getattr__(self, name: str) -> AsyncResource:
        if name.startswith("_"):
            raise AttributeError(name)
        return AsyncResource(self, (name,))

    def resource(self, path: str) -> AsyncResource:
        return AsyncResource(self, tuple(part.replace("-", "_") for part in path.split("/")))

    def allow_writes(self) -> AbstractContextManager[None]:
        return self._core.allow_writes()

    async def whoami(self) -> Any:
        """Who is calling: a robot's id and scopes, or a person's account."""
        auth = self._core.auth
        return await self.request("GET", auth.whoami_path if auth else "/api/v1/me")

    async def refresh_spec(self) -> None:
        await self._run(self._core.load(force=True))

    async def operations(self) -> list[Operation]:
        return list((await self._run(self._core.load())).operations)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, object] | None = None,
        json_body: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        return await self._run(
            self._core.raw(
                method, path, params=params, json_body=json_body, headers=headers
            )
        )

    async def _send(self, request: Request, timeout: float | None) -> Response:
        try:
            async with self._http.stream(**_arguments(self._core, request, timeout)) as response:
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > MAX_RESPONSE_BYTES:
                        raise _too_large()
                headers = {k.lower(): v for k, v in response.headers.items()}
                return Response(response.status_code, headers, bytes(content))
        except httpx.HTTPError as error:
            raise _failure(error) from error

    async def _run(self, flow: Flow[T], *, locked: bool = False) -> T:
        value: Any = None
        failure: BaseException | None = None
        while True:
            try:
                effect = flow.throw(failure) if failure else flow.send(value)
            except StopIteration as done:
                return done.value  # type: ignore[no-any-return]
            value, failure = None, None
            try:
                if isinstance(effect, Send):
                    value = await self._send(effect.request, effect.timeout)
                elif isinstance(effect, Sleep):
                    await asyncio.sleep(effect.seconds)
                elif isinstance(effect, Locked):
                    if locked:
                        value = await self._run(effect.flow, locked=True)
                    else:
                        async with self._lock:
                            value = await self._run(effect.flow, locked=True)
            except BaseException as error:
                failure = error
