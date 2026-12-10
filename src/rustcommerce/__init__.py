"""Python client for RustCommerce, built at run time from the server's API description."""

from __future__ import annotations

from ._engine import ApiDeprecationWarning
from ._version import __version__
from .auth import KeyringStore, MemoryStore, RobotAuth, SessionAuth, TokenStore, generate_key
from .client import AsyncClient, AsyncPage, Client, Page
from .errors import (
    ApiError,
    AuthError,
    Conflict,
    NotFound,
    PermissionDenied,
    RateLimited,
    RustCommerceError,
    ServerError,
    SpecError,
    TransportError,
    UnknownOperation,
    UsageError,
    ValidationError,
    WriteRefused,
)
from .types import Download, Record, ResponseMeta

__all__ = [
    "ApiDeprecationWarning",
    "ApiError",
    "AsyncClient",
    "AsyncPage",
    "AuthError",
    "Client",
    "Conflict",
    "Download",
    "KeyringStore",
    "MemoryStore",
    "NotFound",
    "Page",
    "PermissionDenied",
    "RateLimited",
    "Record",
    "ResponseMeta",
    "RobotAuth",
    "RustCommerceError",
    "ServerError",
    "SessionAuth",
    "SpecError",
    "TokenStore",
    "TransportError",
    "UnknownOperation",
    "UsageError",
    "ValidationError",
    "WriteRefused",
    "__version__",
    "generate_key",
]
