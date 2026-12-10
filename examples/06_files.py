"""Send a picture and save an export. WRITES with ``--image``.

    python examples/06_files.py SKU-42                       # export only
    python examples/06_files.py SKU-42 --image mug.png       # also upload (your account)

The export needs ``catalog:write``. Uploading is for people: sign in first (example 05).
"""

import os
import sys
from pathlib import Path

from rustcommerce import Client, Download, KeyringStore, NotFound, SessionAuth


def main(sku: str, image: Path | None) -> None:
    url = os.environ["RUSTCOMMERCE_URL"].rstrip("/")
    with Client(url, auth=SessionAuth(KeyringStore(url))) as rc:
        try:
            product = rc.products.get(sku)
        except NotFound:
            sys.exit(f"no product has the SKU {sku}")

        export = rc.products.export.get(product.id)
        if isinstance(export, Download):
            # The name comes from the server, made safe; an existing file is kept.
            print("saved", export.save(overwrite=False))
        else:
            print(export)

        if image is not None:
            added = rc.products.images.create(product.id, image=image)
            print("uploaded", added.image_id)


if __name__ == "__main__":
    arguments = sys.argv[1:]
    if not arguments:
        sys.exit(__doc__)
    picture = Path(arguments[2]) if arguments[1:2] == ["--image"] else None
    main(arguments[0], picture)
