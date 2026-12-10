"""Create, find, change and delete a product. WRITES: use a test or sandbox server.

Needs the ``catalog:write`` permission.

    python examples/02_manage_products.py --apply
"""

import sys
import uuid
from decimal import Decimal

from rustcommerce import Client, Conflict, RobotAuth, ValidationError


def main(apply: bool) -> None:
    # `protected` refuses every change outside `allow_writes()`: a safe default for scripts.
    with Client(auth=RobotAuth.from_env(), protected=True) as rc:
        if not apply:
            print("pass --apply to create and delete a product")
            return

        sku = f"EXAMPLE-{uuid.uuid4().hex[:8]}"
        with rc.allow_writes():
            try:
                created = rc.products.create(
                    name="Example mug",
                    sku=sku,
                    net_prices={"default": Decimal("12.50")},  # money is never a float
                    product_type="service",
                    stocks_managed=False,
                )
            except ValidationError as error:
                sys.exit(f"the server refused the product: {error.code} {error.title}")

            try:
                # A SKU works where an id is expected.
                product = rc.products.get(sku)
                print("created", created.id, "price", product.net_prices["default"])

                # A change names the version it was based on.
                rc.products.update(product.id, if_match=product.version, name="Example cup")

                try:
                    rc.products.update(product.id, if_match=product.version, name="Too late")
                except Conflict as error:
                    print("stale version refused:", error.code)
            finally:
                rc.products.delete(created.id, hard=True)
                print("deleted", sku)


if __name__ == "__main__":
    main("--apply" in sys.argv[1:])
