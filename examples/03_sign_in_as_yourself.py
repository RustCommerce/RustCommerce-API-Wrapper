"""Use your own account instead of a robot. Changes nothing.

Sign in once; the session is kept in the operating system's keyring:

    pip install "rustcommerce[keyring]"
    rustcommerce login --url "$RUSTCOMMERCE_URL"
    rustcommerce login --url "$RUSTCOMMERCE_URL" --no-strict-tls # Only dev mode
    python examples/03_sign_in_as_yourself.py
"""

import os

from rustcommerce import AuthError, Client, KeyringStore, SessionAuth


def main() -> None:
    url = os.environ["RUSTCOMMERCE_URL"].rstrip("/")
    with Client(url, auth=SessionAuth(KeyringStore(url))) as rc:
        try:
            me = rc.whoami()
        except AuthError:
            raise SystemExit(f"run: rustcommerce login --url {url}") from None
        print("signed in as", me.email)

        # What you can call depends on your permissions.
        names = [operation.name for operation in rc.operations()]
        print(len(names), "operations, for example:", ", ".join(names[:5]))


if __name__ == "__main__":
    main()
