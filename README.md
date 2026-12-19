# rustcommerce — Python client

A Python interface to [RustCommerce](https://github.com/Jxtopher/rustcommerce).

The client reads the server's OpenAPI description when it runs, as `rcom` does. A new
endpoint is usable as soon as the server has it, with no new release of this library.

Documentation: [https://rustcommerce.github.io/RustCommerce-API-Wrapper/](https://rustcommerce.github.io/RustCommerce-API-Wrapper/) (English and French;
[how to build it](https://github.com/RustCommerce/RustCommerce-API-Wrapper/blob/main/docs/contributing-docs.md)). Changes are listed in the
[changelog](https://github.com/RustCommerce/RustCommerce-API-Wrapper/blob/main/CHANGELOG.md).

## Install

```sh
pip install rustcommerce              # robot accounts
pip install "rustcommerce[keyring]"   # also sign in as yourself
```

Python 3.11 or later.

## Quick start (robot account)

Make a key, register the public part on a robot in the back-office, and have it approved:

```sh
rustcommerce keygen --out robot.key
```

```sh
export RUSTCOMMERCE_URL=https://shop.example.com   # exactly the server's public address
export RUSTCOMMERCE_ROBOT_ID=...
export RUSTCOMMERCE_ROBOT_KID=...
export RUSTCOMMERCE_ROBOT_KEY_FILE=robot.key
```

```python
from rustcommerce import Client, RobotAuth

with Client(auth=RobotAuth.from_env()) as rc:
    me = rc.whoami()
    print(me.scopes)
```

## Sign in as yourself

```sh
rustcommerce login --url https://shop.example.com
```

```python
from rustcommerce import Client, KeyringStore, SessionAuth

url = "https://shop.example.com"
with Client(url, auth=SessionAuth(KeyringStore(url))) as rc:
    ...
```

The server must have device sign-in turned on, and must accept the client id
`rustcommerce-python`.

`rc.whoami()` works for both kinds of account: a robot gets `robot_id` and `scopes`, a
person their profile.

## Examples

Runnable programs are in [examples/](https://github.com/RustCommerce/RustCommerce-API-Wrapper/blob/main/examples/README.md): products, orders, the
asynchronous client, your own account, files and errors.

## Calling the API

Names come from the description: `rc.<resource>.<verb>()`. For orders, `rc.orders` is the
shop's, `rc.my_orders` the signed-in person's own, and `rc.fulfilment.orders` a robot's.

```python
for product in rc.products.list(search="mug"):  # all pages, read as needed
    print(product.sku, product["name"])

product = rc.products.get("SKU-42")             # a SKU or reference works where an id does
page = rc.products.list(per_page=20)
page.items, page.total
```

- Path parameters are positional; query parameters and body fields are keyword arguments.
- `json_body=` sends a body as it is. `idempotency_key=` and `timeout=` apply to any call.
- A header parameter is a keyword too, such as the version a change is based on:
  `rc.products.update(product.id, if_match=product.version, name="New name")`.
- Files: pass a `pathlib.Path`, bytes or a binary file object.
  `rc.products.images.create(product_id, image=Path("mug.png"))`
- A downloaded file is a `Download`: `download.save("invoices/")`.
- Decimal numbers are read as `Decimal` and sent back as exact numbers, never through
  `float`.

Find out what exists:

```sh
rustcommerce describe orders
rustcommerce describe products.get
```

`help(rc.products.get)` and `dir(rc.products)` work too.

## Catalog as code

Push a catalog folder, the one `rcom catalog` uses:

```sh
pip install "rustcommerce[catalog]"
rustcommerce catalog push my-catalog --url https://shop.example.com
```

See [Catalog as code](https://rustcommerce.github.io/RustCommerce-API-Wrapper/catalog.html).

## Asynchronous

```python
async with AsyncClient(auth=RobotAuth.from_env()) as rc:
    async for product in rc.products.list():
        ...
    order = await rc.orders.get(order_id)
```

## Errors

```python
from rustcommerce import Conflict, NotFound, ValidationError
```

Every refusal is an `ApiError` with `status`, `code`, `detail` and `retry_after`.

## Behaviour

- Retries: three attempts. `429` is always retried; `502`-`504` and network failures only
  for reads and for requests with an idempotency key. Uploads are never retried.
- `POST`, `PATCH` and `DELETE` get an `Idempotency-Key` automatically.
- `Client(protected=True)` refuses every change outside `with rc.allow_writes():`.
- The description is cached for 24 hours per server and identity.

## Editor completion (optional)

```sh
rustcommerce stubs --url https://shop.example.com --out typings
```

```python
from rustcommerce_api import typed   # with typings/ on your path

rc = typed(Client(...))
```

## Security

HTTPS is required (plain HTTP only to localhost) and certificate verification cannot be
disabled; use `ca_file=` for a private authority. Redirects are not followed. See
[SECURITY.md](https://github.com/RustCommerce/RustCommerce-API-Wrapper/blob/main/SECURITY.md).

## Development

```sh
uv sync
uv run ruff check
uv run mypy
uv run pytest
```

Releases are started by hand: see [RELEASING.md](https://github.com/RustCommerce/RustCommerce-API-Wrapper/blob/main/RELEASING.md).

Tests use `tests/fixtures/openapi.json`, a copy of a server's `/api/v1/openapi.json`, and a
fake transport: no server is needed.
