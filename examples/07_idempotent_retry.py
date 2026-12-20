"""Make a creation safe to repeat. WRITES: use a test or sandbox server.

Needs the ``catalog:write`` permission.

The client already sends an ``Idempotency-Key`` and keeps it when it retries by itself. Giving
your own key extends that to *your* retries: if the program stops after the request was sent and
you run it again, the same key returns the first answer instead of creating a second product.

    python examples/07_idempotent_retry.py --apply
"""

import sys
import uuid
from decimal import Decimal

from rustcommerce import ApiError, Client, RobotAuth


def main(apply: bool) -> None:
    with Client(auth=RobotAuth.from_env(), protected=True) as rc:
        if not apply:
            print("pass --apply to create and delete a product")
            return

        # Keep the key with whatever you are doing (an order number, a file name, a job id):
        # the same work gets the same key, whenever it is repeated.
        key = f"example-{uuid.uuid4()}"
        body = {
            "name": "Idempotent example",
            "sku": f"IDEM-{uuid.uuid4().hex[:8]}",
            "net_prices": {"default": Decimal("4.20")},
            "product_type": "service",
            "stocks_managed": False,
        }

        with rc.allow_writes():
            first = rc.products.create(**body, idempotency_key=key)
            try:
                # The program "ran again": same key, same request.
                again = rc.products.create(**body, idempotency_key=key)
                print("same product:", first.id == again.id)
                print("answered from memory:", again.response_meta.replayed)

                # The same key for another request is refused, never silently mixed up.
                try:
                    rc.products.create(**{**body, "name": "Another"}, idempotency_key=key)
                except ApiError as error:
                    print("different request refused:", error.status, error.code)
            finally:
                rc.products.delete(first.id, hard=True)


if __name__ == "__main__":
    main("--apply" in sys.argv[1:])
