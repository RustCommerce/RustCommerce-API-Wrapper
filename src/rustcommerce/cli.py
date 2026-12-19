"""``rustcommerce``: sign in, make a robot key, explore operations, generate stubs."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import stubs
from ._cache import SpecCache
from ._core import describe
from ._http import check_base_url
from .auth import KeyringStore, RobotAuth, SessionAuth, generate_key
from .auth.base import Auth
from .auth.session import CLIENT_ID, DeviceCode, device_login
from .client import Client
from .errors import RustCommerceError

if TYPE_CHECKING:
    from .catalog import Drift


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


def _ask(drifted: list[Drift]) -> list[str]:
    for item in drifted:
        print(f"  edited on the server: {_safe(item.kind)} {_safe(item.key)}")
    answer = input(f"Overwrite these {len(drifted)} with the folder's version? [y/N] ")
    return [item.key for item in drifted] if answer.strip().lower() in ("y", "yes") else []


def _catalog(args: argparse.Namespace) -> None:
    from . import catalog  # needs PyYAML, which only these commands do

    if args.action == "verify":
        repository = catalog.load(args.path)
        print(f"{len(repository.products)} product(s), no problem")
        return
    url = args.url or os.environ.get("RUSTCOMMERCE_URL")
    with Client(
        url, auth=_auth(url), ca_file=args.ca_file, strict_tls=not args.no_strict_tls
    ) as client:
        if args.action == "plan":
            plan = catalog.plan(client, args.path, only=args.only)
            _show_taxonomy(plan.taxonomy)
            for item in plan.drifted:
                also = ", and changed in the folder" if item.repo_changed else ""
                print(f"  {_safe(item.key)}: edited on the server{also}")
            print(
                f"{len(plan.create)} to create, {len(plan.update)} to update, "
                f"{len(plan.unchanged)} unchanged, {len(plan.drifted)} edited on the server, "
                f"{len(plan.absent)} no longer in the folder. Nothing was sent."
            )
            return
        on_drift = args.on_drift or catalog.load(args.path).on_drift
        if on_drift == "ask" and sys.stdin.isatty():
            on_drift = _ask
        report = catalog.push(
            client,
            args.path,
            on_drift=on_drift,
            only=args.only,
            dry_run=args.dry_run,
            media=not args.no_media,
            resend=args.resend,
        )
    _show_taxonomy(report.taxonomy)
    would = "would be " if report.dry_run else ""
    print(
        f"Products: {report.created} {would}created, {report.updated} {would}updated, "
        f"{report.unchanged} unchanged, {len(report.errors)} refused"
    )
    for row in report.skipped_drift:
        print(f"  {_safe(row.get('sku'))}: edited on the server, left as it is")
    for row in report.errors:
        print(f"  {_safe(row.get('sku'))}: {_safe(row.get('message'))}")
    if not (report.dry_run or args.no_media):
        print(
            f"Media: {report.media_added} added, {report.media_changed} changed, "
            f"{report.files_sent} file(s) sent"
        )
    for sku, reason in report.media_failed.items():
        print(f"  {_safe(sku)}: {_safe(reason)}")
    if not report.ok:
        raise RustCommerceError("something was refused")
    if args.strict and report.left_alone:
        raise RustCommerceError(f"{report.left_alone} item(s) left as edited on the server")


def _safe(value: object) -> str:
    """What the server sent, without the characters that could drive a terminal."""
    return "".join(c for c in str(value) if c.isprintable())


def _show_taxonomy(report: dict[str, Any] | None) -> None:
    if report is None:
        return
    print(
        f"Reference data: {report.get('created', 0)} created, {report.get('updated', 0)} "
        f"updated, {report.get('unchanged', 0)} unchanged, "
        f"{len(report.get('errors') or [])} refused"
    )
    for row in report.get("skipped_drift") or []:
        fields = ", ".join(map(_safe, row.get("fields") or []))
        print(f"  {_safe(row.get('kind'))} {_safe(row.get('key'))}: kept ({fields})")
    for row in report.get("errors") or []:
        print(
            f"  {_safe(row.get('kind'))} {_safe(row.get('key'))}: {_safe(row.get('message'))}"
        )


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

    group = commands.add_parser("catalog", help="check or push a catalog folder")
    actions = group.add_subparsers(required=True, dest="action")
    for name, help_text in (
        ("verify", "check the folder, without a server"),
        ("plan", "show what a push would do"),
        ("push", "send the folder to the server"),
    ):
        sub = actions.add_parser(name, help=help_text)
        sub.set_defaults(run=_catalog)
        sub.add_argument("path", nargs="?", default=".", help="the catalog folder")
        if name == "verify":
            continue
        sub.add_argument("--url", help="server address (default: RUSTCOMMERCE_URL)")
        sub.add_argument("--ca-file", help="additional certificate authority")
        sub.add_argument("--no-strict-tls", action="store_true", help="see `login`")
        sub.add_argument(
            "--only", action="append", default=[], metavar="SKU", help="only this product"
        )
        if name == "push":
            sub.add_argument("--dry-run", action="store_true", help="write nothing")
            sub.add_argument("--on-drift", choices=("skip", "overwrite", "ask"))
            sub.add_argument("--no-media", action="store_true", help="no pictures or files")
            sub.add_argument("--resend", action="store_true", help="send unchanged ones too")
            sub.add_argument(
                "--strict", action="store_true", help="fail when something was left alone"
            )

    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (RustCommerceError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
