"""``rustcommerce``: sign in, make a robot key, explore operations, generate stubs."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from . import stubs
from ._cache import SpecCache
from ._core import describe
from ._http import check_base_url
from .auth import KeyringStore, RobotAuth, SessionAuth, generate_key
from .auth.base import Auth
from .auth.session import CLIENT_ID, DeviceCode, device_login
from .client import Client
from .errors import RustCommerceError


def _auth(url: str | None) -> Auth | None:
    """A robot from the environment, else a stored session, else nobody."""
    if os.environ.get("RUSTCOMMERCE_ROBOT_ID"):
        return RobotAuth.from_env()
    if url:
        try:
            store = KeyringStore(check_base_url(url))
        except RustCommerceError:
            return None
        if store.load() is not None:
            return SessionAuth(store)
    return None


def _client(args: argparse.Namespace) -> Client:
    url = args.url or os.environ.get("RUSTCOMMERCE_URL")
    if args.spec:
        return Client(url or "http://localhost", spec=args.spec)
    return Client(url, auth=_auth(url), ca_file=args.ca_file, strict_tls=not args.no_strict_tls)


def _forget_description(client: Client) -> None:
    """The next account must not see the previous one's cached operations."""
    SpecCache(client._core.base_url, "session").path.unlink(missing_ok=True)


def _show(code: DeviceCode) -> None:
    print(f"Open {code.verification_uri}")
    print(f"and enter the code {code.user_code}", flush=True)


def _login(args: argparse.Namespace) -> None:
    with Client(args.url, ca_file=args.ca_file, strict_tls=not args.no_strict_tls) as client:
        store = KeyringStore(client._core.base_url)
        client._run(device_login(store, _show, client_id=args.client_id))
        _forget_description(client)
    print("Signed in.")


def _logout(args: argparse.Namespace) -> None:
    with Client(args.url, ca_file=args.ca_file, strict_tls=not args.no_strict_tls) as client:
        _forget_description(client)
        client._run(SessionAuth(KeyringStore(client._core.base_url)).logout())
    print("Signed out.")


def _keygen(args: argparse.Namespace) -> None:
    seed, public = generate_key()
    # "x": never overwrite a key. 0o600 only protects on Unix.
    descriptor = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as handle:
        handle.write(seed + "\n")
    print(f"Private key written to {args.out}")
    print(f"Public key to register on the robot: {public}")


def _describe(args: argparse.Namespace) -> None:
    with _client(args) as client:
        operations = client.operations()
        wanted = args.name or ""
        matching = [o for o in operations if o.name == wanted]
        if matching:
            signature, doc = describe(matching[0])
            print(f"{wanted}{signature}\n\n{doc}")
            return
        for operation in operations:
            if operation.name.startswith(wanted):
                print(f"{operation.name:55} {operation.method:6} {operation.path}")


def _stubs(args: argparse.Namespace) -> None:
    with _client(args) as client:
        client.operations()
        assert client._core.catalog is not None  # noqa: S101
        for path in stubs.write(client._core.catalog, Path(args.out)):
            print(path)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rustcommerce", description=__doc__)
    commands = parser.add_subparsers(required=True)

    def command(name: str, run: object, help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text)
        sub.set_defaults(run=run)
        sub.add_argument("--url", help="server address (default: RUSTCOMMERCE_URL)")
        sub.add_argument("--ca-file", help="additional certificate authority")
        sub.add_argument(
            "--no-strict-tls",
            action="store_true",
            help="accept a certificate that is not strictly well formed (Python 3.13+)",
        )
        return sub

    login = command("login", _login, "sign in as yourself (device grant)")
    login.add_argument("--client-id", default=CLIENT_ID)
    command("logout", _logout, "end the stored session")
    keygen = command("keygen", _keygen, "make a robot key pair")
    keygen.add_argument("--out", required=True, help="file for the private key")
    description = command("describe", _describe, "list operations, or explain one")
    description.add_argument("name", nargs="?")
    description.add_argument("--spec", help="read the description from a file")
    stub = command("stubs", _stubs, "generate type stubs for your editor")
    stub.add_argument("--out", default="typings")
    stub.add_argument("--spec", help="read the description from a file")

    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (RustCommerceError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
