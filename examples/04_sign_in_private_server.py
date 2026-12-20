"""Sign in through the back-office page, on a server with a private certificate authority.

Changes nothing. The first run asks you to approve the program in the browser; the next ones
reuse the session kept in the operating system's keyring.

    pip install "rustcommerce[keyring]"
    export RUSTCOMMERCE_URL=https://rcom.quark.lan
    export RUSTCOMMERCE_CA_FILE=/path/to/ca.pem      # only for a private authority
    export RUSTCOMMERCE_STRICT_TLS=0                 # only if that authority is badly formed
    python examples/04_sign_in_private_server.py

On the first run it prints something like:

    Open https://rcom.quark.lan/backoffice/device
    and enter the code BCDF-GHJK

Open that page signed in to the back-office, type the code, check who asks, and approve.
"""

import os
import subprocess
import sys

from rustcommerce import AuthError, Client, KeyringStore, SessionAuth


def sign_in(url: str, ca_file: str | None, strict_tls: bool) -> None:
    """Runs `rustcommerce login`, which shows the page and the code and waits for approval."""
    command = [sys.executable, "-m", "rustcommerce", "login", "--url", url]
    if ca_file:
        command += ["--ca-file", ca_file]
    if not strict_tls:
        command.append("--no-strict-tls")
    subprocess.run(command, check=True)  # noqa: S603  (our own command, no shell)


def main() -> None:
    # The same address, written the same way, everywhere: the keyring is keyed by it.
    url = os.environ["RUSTCOMMERCE_URL"].rstrip("/")
    ca_file = os.environ.get("RUSTCOMMERCE_CA_FILE")
    # Python 3.13 rejects an authority without the keyCertSign key usage: best fixed by issuing
    # it again. Setting this to 0 relaxes only that check; the chain and the name stay verified.
    strict_tls = os.environ.get("RUSTCOMMERCE_STRICT_TLS") != "0"

    # Certificate checks cannot be turned off: a private authority is added, not skipped.
    session = SessionAuth(KeyringStore(url))
    with Client(url, auth=session, ca_file=ca_file, strict_tls=strict_tls) as rc:
        try:
            me = rc.whoami()
        except AuthError:
            sign_in(url, ca_file, strict_tls)
            me = rc.whoami()
        print("signed in as", me.email)


if __name__ == "__main__":
    main()
