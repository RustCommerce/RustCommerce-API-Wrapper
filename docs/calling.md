# Calling the API

## Names {#names}

A call is `rc.<resource>.<verb>()`. The names come from the description, so they are those of
the server you talk to:

```python
rc.products.list()
rc.products.get(product_id)
rc.my_orders.list()          # your own orders
rc.orders.list()             # the shop's orders
rc.fulfilment.orders.list()  # a robot's
```

`rustcommerce describe` lists them, and `help(rc.products.get)` explains one. A dash becomes
an underscore, and a Python keyword gets a trailing one.

## Arguments {#arguments}

- Parameters of the path are positional.
- Query parameters, body fields and headers are keyword arguments.
- `json_body=` sends a body as it is.
- `idempotency_key=` and `timeout=` apply to any call.

A SKU or a reference works where an identifier is expected, when the server says how to look
it up:

```python
product = rc.products.get("SKU-42")
```

A change names the version it was based on:

```python
rc.products.update(product.id, if_match=product.version, name="New name")
```

## Results {#results}

An answer is a `Record`: a dictionary whose fields are also attributes. A field named like a
dictionary method, such as `items`, is only reachable with brackets. Decimal numbers are read
as `Decimal` and sent back as exact numbers, never through `float`.

## Lists {#lists}

A paginated list returns a `Page`. Iterating over it reads the following pages as needed:

```python
for product in rc.products.list():
    ...

page = rc.products.list(per_page=20)
page.items, page.total
```

Giving `page=` asks for that page only.

## Files {#files}

Pass a `pathlib.Path`, bytes or a binary file object, 25 MiB at most:

```python
rc.products.images.create(product_id, image=Path("mug.png"))
```

A file the server returns is a `Download`. `download.save("exports/")` writes it under a safe
name and never replaces a file unless you ask.

## Asynchronous client {#async}

`AsyncClient` has the same surface:

```python
async with AsyncClient(auth=RobotAuth.from_env()) as rc:
    async for product in rc.products.list():
        ...
    order = await rc.orders.get(order_id)
```

## Anything else {#raw}

`rc.request("GET", "/api/v1/...")` calls any route under `/api/v1`.

## The API description {#description}

It is cached for 24 hours per server and account, then checked with the server. A cached copy
is used when the server cannot be reached, never after a refusal. A name that is not found
triggers one refresh, and `rc.refresh_spec()` forces one. `Client(spec="openapi.json")` reads
it from a file instead.
