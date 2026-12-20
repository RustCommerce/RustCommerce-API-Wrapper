"""Read the catalog: search, page through results, find one product. Changes nothing.

    python examples/05_read_catalog.py [WORDS]
"""

import sys

from rustcommerce import Client, RobotAuth


def main(words: str) -> None:
    with Client(auth=RobotAuth.from_env()) as rc:
        # Filters are keyword arguments; `per_page` sizes the pages.
        filters = {"search": words} if words else {}
        found = rc.products.list(**filters, per_page=10)
        print(f"{found.total} products" + (f" match {words!r}" if words else ""))

        # `.items` is this page alone.
        for product in found.items:
            print(" ", product.sku or "(no SKU)", product["name"])

        # Pages one at a time, to show progress or to stop early (each is one request).
        for number, page in enumerate(found.pages(), start=1):
            print(f"page {number}: {len(page.items)} products")
            if number == 3:
                break

        # Iterating the list itself goes through every page, only as far as you read.
        count = sum(1 for _ in found)
        print(count, "products read in all")

        # Asking for `page=` gives that page alone, as a plain list.
        second = rc.products.list(**filters, per_page=10, page=2)
        print("page 2 holds", len(second), "products")

        # A SKU works where an identifier is expected; prices are exact Decimals.
        first = found.first()
        if first is not None:
            product = rc.products.get(first.sku)
            print(product.sku, "costs", product.net_prices["default"])


if __name__ == "__main__":
    main(" ".join(sys.argv[1:]))
