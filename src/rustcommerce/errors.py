"""Exceptions raised by the client. None of them ever carries a credential."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

_URN = "urn:rustcommerce:error:"


class RustCommerceError(Exception):
    """Base class of everything this library raises on purpose."""


class UsageError(RustCommerceError, ValueError):
    """The call cannot be sent as written (bad argument, unsafe value, bad address)."""


class UnknownOperation(RustCommerceError, AttributeError):
    """The API description offers no such resource or verb to this account."""


class SpecError(RustCommerceError):
    """The API description cannot be used."""


class TransportError(RustCommerceError):
    """No usable answer: connection refused, timeout, answer too large."""


class WriteRefused(RustCommerceError):
    """A change was attempted on a protected client outside ``allow_writes()``."""


class ApiError(RustCommerceError):
    """The server refused the request (``application/problem+json``)."""

    def __init__(
        self,
        status: int,
        title: str,
        *,
        code: str | None = None,
        detail: str | None = None,
        body: Mapping[str, Any] | None = None,
        retry_after: int | None = None,
        request_id: str | None = None,
    ) -> None:
        self.status = status
        self.title = title
        self.code = code
        self.detail = detail
        self.body: Mapping[str, Any] = body or {}
        self.retry_after = retry_after
        self.request_id = request_id
        super().__init__(f"{status} {title}" + (f": {detail}" if detail else ""))

    @property
    def warnings(self) -> list[Any]:
        """The ``warnings`` of a ``422 content_warning``."""
        found = self.body.get("warnings")
        return found if isinstance(found, list) else []


class AuthError(ApiError):
    """401: not signed in, or the credential was refused."""


class PermissionDenied(ApiError):
    """403."""


class NotFound(ApiError):
    """404."""


class Conflict(ApiError):
    """409, 412 or 428: the resource is not in the state the request assumed."""


class ValidationError(ApiError):
    """400, 413, 415 or 422."""


class RateLimited(ApiError):
    """429."""


class ServerError(ApiError):
    """5xx."""


_BY_STATUS: dict[int, type[ApiError]] = {
    400: ValidationError,
    401: AuthError,
    403: PermissionDenied,
    404: NotFound,
    409: Conflict,
    412: Conflict,
    413: ValidationError,
    415: ValidationError,
    422: ValidationError,
    428: Conflict,
    429: RateLimited,
}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def error_from_response(status: int, headers: Mapping[str, str], content: bytes) -> ApiError:
    """The exception a refusal stands for."""
    try:
        parsed = json.loads(content)
    except (ValueError, RecursionError):
        parsed = None
    body: Mapping[str, Any] = parsed if isinstance(parsed, dict) else {}
    kind = _text(body.get("type")) or ""
    code = _text(body.get("code")) or (kind[len(_URN) :] if kind.startswith(_URN) else None)
    # The OAuth endpoints answer {"error": "..."} instead of a problem document.
    code = code or _text(body.get("error"))
    retry_after = headers.get("retry-after", "").strip()
    cls = _BY_STATUS.get(status, ServerError if status >= 500 else ApiError)
    return cls(
        status,
        _text(body.get("title")) or code or "request refused",
        code=code,
        detail=_text(body.get("detail")),
        body=body,
        retry_after=int(retry_after) if retry_after.isdigit() else None,
        request_id=headers.get("x-request-id"),
    )
