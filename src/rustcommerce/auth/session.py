"""A person: the device authorization grant (RFC 8628), then rotating refresh tokens."""

from __future__ import annotations

import hashlib
import json
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import platformdirs
from filelock import FileLock

from .._effects import Flow, Locked, Send, Sleep
from .._http import Request, Response
from ..errors import (
    AuthError,
    RustCommerceError,
    TransportError,
    UsageError,
    error_from_response,
)
from .base import Auth, jwt_expiry

CLIENT_ID = "rustcommerce-python"
CODE_PATH = "/api/v1/auth/device/code"
TOKEN_PATH = "/api/v1/auth/device/token"  # noqa: S105  (a route, not a secret)
REFRESH_PATH = "/api/v1/auth/refresh"
LOGOUT_PATH = "/api/v1/auth/logout"
_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"
_RENEW_BEFORE = 60
#: Not ``rcom``'s entry: two programs spending the same single-use refresh token would look
#: like a theft to the server and end the session.
_SERVICE = "rustcommerce-python"


class TokenStore(ABC):
    """Where the refresh token of one server is kept."""

    @abstractmethod
    def load(self) -> str | None: ...

    @abstractmethod
    def save(self, refresh_token: str) -> None: ...

    @abstractmethod
    def delete(self) -> None: ...

    def lock(self) -> AbstractContextManager[Any]:
        """Held while a refresh token is spent, against other processes."""
        return nullcontext()


class MemoryStore(TokenStore):
    """Keeps the token for the life of the process only."""

    def __init__(self, refresh_token: str | None = None) -> None:
        self._token = refresh_token

    def load(self) -> str | None:
        return self._token

    def save(self, refresh_token: str) -> None:
        self._token = refresh_token

    def delete(self) -> None:
        self._token = None


class KeyringStore(TokenStore):
    """The operating system's keyring (``pip install rustcommerce[keyring]``)."""

    def __init__(self, base_url: str) -> None:
        try:
            import keyring
        except ImportError as error:
            raise UsageError("install the keyring extra: rustcommerce[keyring]") from error
        self._keyring = keyring
        self._account = base_url
        digest = hashlib.sha256(base_url.encode()).hexdigest()[:16]
        self._lock_path = Path(platformdirs.user_state_dir("rustcommerce-python")) / (
            f"{digest}.lock"
        )

    def load(self) -> str | None:
        return self._keyring.get_password(_SERVICE, self._account)

    def save(self, refresh_token: str) -> None:
        self._keyring.set_password(_SERVICE, self._account, refresh_token)

    def delete(self) -> None:
        if self.load() is not None:
            self._keyring.delete_password(_SERVICE, self._account)

    def lock(self) -> AbstractContextManager[Any]:
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        return FileLock(self._lock_path, timeout=30)


def _json_post(path: str, payload: dict[str, str]) -> Request:
    return Request(
        "POST",
        path,
        headers={"content-type": "application/json"},
        content=json.dumps(payload).encode(),
    )


def _form_post(path: str, form: dict[str, str]) -> Request:
    return Request(
        "POST",
        path,
        headers={"content-type": "application/x-www-form-urlencoded"},
        content=urlencode(form).encode(),
    )


def _fail(response: Response) -> RustCommerceError:
    return error_from_response(response.status, response.headers, response.content)


class SessionAuth(Auth):
    """Signs calls as a person who ran ``rustcommerce login``."""

    def __init__(self, store: TokenStore, *, clock: Callable[[], float] = time.time) -> None:
        self._store = store
        self._clock = clock
        self._access: str | None = None
        self.identity = "session"

    def __repr__(self) -> str:
        return f"SessionAuth(store={type(self._store).__name__})"

    def _fresh(self) -> bool:
        if self._access is None:
            return False
        expiry = jwt_expiry(self._access)
        return expiry is None or self._clock() < expiry - _RENEW_BEFORE

    def _renew(self) -> Flow[str]:
        if self._access is not None and self._fresh():
            return self._access
        # The lock covers read, spend and save: the token is single use.
        with self._store.lock():
            refresh_token = self._store.load()
            if refresh_token is None:
                raise AuthError(401, "not signed in: run `rustcommerce login`")
            response = yield Send(_json_post(REFRESH_PATH, {"refresh_token": refresh_token}))
            if not response.ok:
                raise _fail(response)
            body = json.loads(response.content)
            self._store.save(str(body["refresh_token"]))
        self._access = str(body["access_token"])
        return self._access

    def authorize(self, request: Request, base_url: str) -> Flow[Request]:
        token: str = yield Locked(self._renew())
        return request.with_headers({"authorization": f"Bearer {token}"})

    def forget(self) -> None:
        self._access = None

    def logout(self) -> Flow[None]:
        """Ends the session on the server and forgets the token, whatever the server says."""
        refresh_token = self._store.load()
        try:
            if refresh_token is not None:
                response = yield Send(
                    _json_post(LOGOUT_PATH, {"refresh_token": refresh_token})
                )
                if not response.ok:
                    raise _fail(response)
        finally:
            self._store.delete()
            self._access = None


@dataclass(frozen=True)
class DeviceCode:
    """What the person must be shown."""

    user_code: str
    verification_uri: str
    expires_in: int
    interval: int
    device_code: str = field(repr=False)


def device_login(
    store: TokenStore,
    on_code: Callable[[DeviceCode], None],
    *,
    client_id: str = CLIENT_ID,
) -> Flow[None]:
    """Asks for codes, shows them, waits for the approval and stores the session."""
    response = yield Send(_form_post(CODE_PATH, {"client_id": client_id}))
    if response.status == 404:
        raise UsageError("this server does not offer device sign-in (it is off by default)")
    if not response.ok:
        raise _fail(response)
    body = json.loads(response.content)
    code = DeviceCode(
        user_code=str(body["user_code"]),
        verification_uri=str(body["verification_uri"]),
        expires_in=min(max(int(body.get("expires_in", 600)), 1), 1800),
        interval=min(max(int(body.get("interval", 5)), 1), 60),
        device_code=str(body["device_code"]),
    )
    if not code.verification_uri.startswith(("https://", "http://")):
        raise UsageError("the server answered an unusable sign-in address")
    on_code(code)

    interval, waited, failures = code.interval, 0, 0
    form = {"grant_type": _GRANT_TYPE, "device_code": code.device_code, "client_id": client_id}
    while waited + interval <= code.expires_in:
        yield Sleep(interval)
        waited += interval
        try:
            response = yield Send(_form_post(TOKEN_PATH, form))
        except TransportError:
            failures += 1
            if failures >= 5:
                raise
            continue
        if response.ok:
            store.save(str(json.loads(response.content)["refresh_token"]))
            return
        error = _fail(response)
        if response.status == 429 or response.status >= 500:
            failures += 1
            if failures >= 5:
                raise error
            continue
        failures = 0
        reason = getattr(error, "code", None)
        if reason == "slow_down":
            interval = min(interval + 5, 60)
        elif reason != "authorization_pending":
            raise error
    raise AuthError(401, "the sign-in code expired before it was approved")
