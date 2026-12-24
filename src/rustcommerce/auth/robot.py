"""Robot accounts: an Ed25519 client assertion for a short token, bound by DPoP (RFC 9449)."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_der_private_key,
    load_pem_private_key,
)

from .._effects import Flow, Locked, Send
from .._http import Request
from ..errors import UsageError, error_from_response
from .base import Auth, b64url, b64url_decode

TOKEN_PATH = "/api/v1/auth/robot/token"  # noqa: S105  (a route, not a secret)
_ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
_ASSERTION_SECONDS = 50  # the server accepts a minute at most
_RENEW_BEFORE = 60


def generate_key() -> tuple[str, str]:
    """A new key pair: ``(private seed, public key)``, both base64url.

    Register the public key on the robot in the back-office; keep the seed secret.
    """
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    return b64url(seed), b64url(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def _load_key(text: str) -> Ed25519PrivateKey:
    """A PEM (PKCS#8) key, the base64 of a PKCS#8 DER key (what the back-office gives), or a
    base64url 32-byte seed."""
    try:
        if "-----BEGIN" in text:
            key = load_pem_private_key(text.encode(), password=None)
        else:
            # Reads both base64 alphabets; a key copied from a page may be wrapped.
            data = b64url_decode("".join(text.split()))
            if len(data) == 32:
                return Ed25519PrivateKey.from_private_bytes(data)
            key = load_der_private_key(data, password=None)
        if isinstance(key, Ed25519PrivateKey):
            return key
    except (ValueError, TypeError, UnsupportedAlgorithm):
        pass  # The message below must not repeat any part of the key.
    raise UsageError("the robot key is not an Ed25519 private key")


class RobotAuth(Auth):
    """Signs calls as a robot account. The key never leaves this object."""

    whoami_path = "/api/v1/robot/me"

    def __init__(
        self,
        robot_id: str,
        key_id: str,
        private_key: str,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.robot_id = robot_id
        self.key_id = key_id
        self.identity = f"robot:{robot_id}"
        self._key = _load_key(private_key)
        self._clock = clock
        self._token: str | None = None
        self._scheme = "DPoP"
        self._expires = 0.0

    def __repr__(self) -> str:
        return f"RobotAuth(robot_id={self.robot_id!r}, key_id={self.key_id!r})"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> RobotAuth:
        """Reads ``RUSTCOMMERCE_ROBOT_ID``, ``_ROBOT_KID`` and ``_ROBOT_KEY`` (or
        ``_ROBOT_KEY_FILE``)."""
        env = os.environ if environ is None else environ
        key = env.get("RUSTCOMMERCE_ROBOT_KEY")
        key_file = env.get("RUSTCOMMERCE_ROBOT_KEY_FILE")
        if not key and key_file:
            try:
                key = Path(key_file).read_text(encoding="ascii")
            except UnicodeDecodeError:  # its message would repeat a byte of the file
                raise UsageError("the robot key file is not a text file") from None
            except OSError as error:  # its message would repeat a key put here by mistake
                raise UsageError(f"cannot read the robot key file: {error.strerror}") from None
        robot_id, key_id = env.get("RUSTCOMMERCE_ROBOT_ID"), env.get("RUSTCOMMERCE_ROBOT_KID")
        if not (robot_id and key_id and key):
            raise UsageError(
                "set RUSTCOMMERCE_ROBOT_ID, RUSTCOMMERCE_ROBOT_KID and "
                "RUSTCOMMERCE_ROBOT_KEY (or RUSTCOMMERCE_ROBOT_KEY_FILE)"
            )
        return cls(robot_id, key_id, key)

    def _jwt(self, header: Mapping[str, Any], claims: Mapping[str, Any]) -> str:
        signing_input = ".".join(
            b64url(json.dumps(part, separators=(",", ":")).encode()) for part in (header, claims)
        )
        return f"{signing_input}.{b64url(self._key.sign(signing_input.encode('ascii')))}"

    def _proof(self, method: str, url: str, token: str | None) -> str:
        public = self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        claims: dict[str, Any] = {
            "htm": method,
            "htu": url,
            "iat": int(self._clock()),
            "jti": str(uuid.uuid4()),
        }
        if token is not None:
            claims["ath"] = b64url(hashlib.sha256(token.encode("ascii")).digest())
        header = {
            "typ": "dpop+jwt",
            "alg": "EdDSA",
            "jwk": {"kty": "OKP", "crv": "Ed25519", "x": b64url(public)},
        }
        return self._jwt(header, claims)

    def _mint(self, base_url: str) -> Flow[str]:
        if self._token and self._clock() < self._expires - _RENEW_BEFORE:
            return self._token
        audience = base_url + TOKEN_PATH
        now = int(self._clock())
        assertion = self._jwt(
            {"alg": "EdDSA", "typ": "JWT", "kid": self.key_id},
            {
                "iss": self.robot_id,
                "sub": self.robot_id,
                "aud": audience,
                "iat": now,
                "exp": now + _ASSERTION_SECONDS,
                "jti": str(uuid.uuid4()),
            },
        )
        form = {
            "grant_type": "client_credentials",
            "client_assertion_type": _ASSERTION_TYPE,
            "client_assertion": assertion,
        }
        response = yield Send(
            Request(
                "POST",
                TOKEN_PATH,
                headers={
                    "content-type": "application/x-www-form-urlencoded",
                    "dpop": self._proof("POST", audience, None),
                },
                content=urlencode(form).encode(),
            )
        )
        if not response.ok:
            raise error_from_response(response.status, response.headers, response.content)
        body = json.loads(response.content)
        self._token = str(body["access_token"])
        self._scheme = "DPoP" if str(body.get("token_type")).lower() == "dpop" else "Bearer"
        self._expires = self._clock() + float(body.get("expires_in", 0))
        return self._token

    def authorize(self, request: Request, base_url: str) -> Flow[Request]:
        token: str = yield Locked(self._mint(base_url))
        headers = {"authorization": f"{self._scheme} {token}"}
        if self._scheme == "DPoP":
            headers["dpop"] = self._proof(request.method, base_url + request.path, token)
        return request.with_headers(headers)

    def forget(self) -> None:
        self._token = None
