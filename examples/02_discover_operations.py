"""Find out what your account can call. Changes nothing.

The operations come from the server's own description, so this lists those of *your* server and
*your* permissions. A robot sees what its scopes open, a person what their roles allow.

    python examples/02_discover_operations.py
"""

import inspect
from functools import reduce
from typing import Any

from rustcommerce import Client, RobotAuth


def main() -> None:
    with Client(auth=RobotAuth.from_env()) as rc:
        operations = rc.operations()
        print(len(operations), "operations")

        # How many, by resource.
        counts: dict[str, int] = {}
        for operation in operations:
            counts[operation.resource[0]] = counts.get(operation.resource[0], 0) + 1
        for resource, count in sorted(counts.items()):
            print(f"  {resource:24} {count}")

        # One of them in detail: its name is the way to call it.
        chosen = next(op for op in operations if op.method == "GET" and op.path_params)
        print()
        print(f"{chosen.method} {chosen.path}")
        print("call it as: rc." + chosen.name + "(...)")
        call: Any = reduce(getattr, chosen.name.split("."), rc)
        print("signature:  ", inspect.signature(call))
        print("summary:    ", chosen.summary)

        # A route the description does not name is still reachable by its path:
        #     rc.request("GET", "/api/v1/...")


if __name__ == "__main__":
    main()
