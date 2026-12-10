from __future__ import annotations

import base64
import json
from abc import ABC, abstractmethod

from .._effects import Flow
from .._http import Request


class Auth(ABC):
    """Adds a credential to a request. One instance serves one client."""

    #: Who this is, to keep each identity's API description apart.
    identity: str
    #: Where this kind of account reads who it is.
    whoami_path: str = "/api/v1/me"

    @abstractmethod
    def authorize(self, request: Request, base_url: str) -> Flow[Request]:
        """The request, signed. Called again for every attempt."""

    @abstractmethod
    def forget(self) -> None:
        """Drops the cached access token, after the server refused it."""


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def jwt_expiry(token: str) -> float | None:
    """The ``exp`` of a token, read without verification: only to know when to renew it."""
    try:
        claims = json.loads(b64url_decode(token.split(".")[1]))
        return float(claims["exp"])
    except (ValueError, KeyError, IndexError, TypeError):
        return None
