"""A warehouse robot: list the orders to prepare, and start preparing them.

Needs the ``orders:read_minimised`` and ``orders:fulfil`` scopes. Without ``--apply`` it
only lists.

    python examples/04_fulfil_orders.py [--apply]
"""

import sys

from rustcommerce import Client, Conflict, RobotAuth


def main(apply: bool) -> None:
    with Client(auth=RobotAuth.from_env()) as rc:
        for summary in rc.fulfilment.orders.list(status="confirmed"):
            print(summary.reference, summary.status)
            if not apply:
                continue
            # A reference works where an id is expected; the detail gives the version.
            order = rc.fulfilment.orders.get(summary.reference)
            try:
                rc.fulfilment.orders.start_prep(order.id, if_match=order.version)
                print("  now preparing")
            except Conflict:
                print("  changed meanwhile, left for the next run")


if __name__ == "__main__":
    main("--apply" in sys.argv[1:])
