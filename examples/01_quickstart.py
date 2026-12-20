"""Connect as a robot and read the catalog. Changes nothing.

    export RUSTCOMMERCE_URL=... RUSTCOMMERCE_ROBOT_ID=... RUSTCOMMERCE_ROBOT_KID=...
    export RUSTCOMMERCE_ROBOT_KEY_FILE=robot.key
    python examples/01_quickstart.py
"""

from itertools import islice

from rustcommerce import Client, RobotAuth


def main() -> None:
    with Client(auth=RobotAuth.from_env()) as rc:
        me = rc.whoami()
        print("scopes:", ", ".join(me.scopes))

        # One request per page, made only when the loop reaches it.
        for product in islice(rc.products.list(per_page=20), 50):
            print(product.sku or "(no SKU)", product["name"])

        page = rc.products.list(per_page=5)
        print(f"{page.total} products, first page holds {len(page.items)}")


if __name__ == "__main__":
    main()
