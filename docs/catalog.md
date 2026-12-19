# Catalog as code

Push a catalog kept as files, in the format of `rcom catalog`, without installing `rcom`.

```sh
pip install "rustcommerce[catalog]"
```

The server must have the catalog routes. The format of the folder is described in the
RustCommerce documentation, under "Catalog as code".

## Command line {#command-line}

```sh
rustcommerce catalog verify my-catalog
rustcommerce catalog plan my-catalog --url https://shop.example.com
rustcommerce catalog push my-catalog --url https://shop.example.com
```

| Command | What it does |
|---|---|
| `verify` | Checks the folder. No server is needed |
| `plan` | Says what a push would do, and writes nothing |
| `push` | Sends the reference data, the products that changed, then their pictures and files |

`push` takes `--only SKU` (repeatable), `--dry-run`, `--no-media`, `--resend` (send unchanged
products too), `--strict` (fail when something was left alone) and `--on-drift`. You sign in as
for any other command, with a robot account or your own.

## From Python {#python}

```python
from rustcommerce import Client, RobotAuth, catalog

with Client(auth=RobotAuth.from_env()) as rc:
    report = catalog.push(rc, "my-catalog")
    if not report.ok:
        print(report.errors, report.media_failed)
```

A refused product does not stop the others: look at `report.ok`. `catalog.plan(rc, folder)`
previews, and `catalog.load(folder)` reads the folder and raises `CatalogError` with every
problem found. There is no asynchronous version.

## What the folder may hold {#strict}

The folder is checked before anything is sent, and nothing in it is silently changed. These are
refused:

- a key written twice in the same mapping;
- a number that cannot be kept exactly, such as `12345678901234567.89`: write it in quotes to
  keep it as text;
- a value in an `images.yaml` `match` that is not text: write `size: "42"`, not `size: 42`;
- an `on_drift` in `catalog.yaml` other than `skip`, `overwrite` or `ask`;
- a `products/` or `taxonomy/` folder that is a link;
- a folder with no `catalog.yaml`, `taxonomy/` or `products/`.

A file that changes between the check and the upload is not sent: the next push sends it.

## Edited on the server {#drift}

A product changed in the back-office since the last push is never overwritten silently.

| `on_drift` | What happens |
|---|---|
| `skip` (default) | It is left as it is, and listed in the report |
| `overwrite` | The folder wins |
| a function | It receives the list and answers the keys to overwrite |

On the command line, `--on-drift ask`, or `on_drift: ask` in `catalog.yaml`, asks in a terminal; without one, the product is left
alone. The server overwrites the reference data all together: it is overwritten only when you
accept every item listed.

## What it does not do {#limits}

- No `pull` and no `resolve`: use `rcom` to write the server's catalog back into files.
- Nothing is removed from the server: no `--prune`. A replaced attachment is the one exception.
- A robot account cannot upload attachments, nor place products in catalogs: the server
  records which person did it.

## Using it with rcom {#rcom}

Both tools compare products by the same fingerprint, so you can use one or the other on the
same folder and the same server. When the server asks to slow down, the push waits and goes on:
many pictures can take several minutes.
