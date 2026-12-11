# Examples

Read them in order: each one builds on the earlier ones.

## Connecting

| File | Shows | Account | Writes |
|---|---|---|---|
| [01_quickstart.py](01_quickstart.py) | Sign in and read | robot | no |
| [02_discover_operations.py](02_discover_operations.py) | What your account can call, and how | robot | no |
| [03_sign_in_as_yourself.py](03_sign_in_as_yourself.py) | Your own account, kept in the OS keyring | you | no |
| [04_sign_in_private_server.py](04_sign_in_private_server.py) | Approve in the browser, private certificate authority | you | no |

## Reading

| File | Shows | Account | Writes |
|---|---|---|---|
| [05_read_catalog.py](05_read_catalog.py) | Search, pages, SKU lookup, exact prices | robot | no |

## Writing

| File | Shows | Account | Writes |
|---|---|---|---|
| [06_manage_products.py](06_manage_products.py) | Create, change with a version, delete | robot | with `--apply` |
| [07_idempotent_retry.py](07_idempotent_retry.py) | Repeat a creation safely | robot | with `--apply` |
| [08_files.py](08_files.py) | Upload a picture, save an export | you | with `--image` |

## Going further

| File | Shows | Account | Writes |
|---|---|---|---|
| [09_async.py](09_async.py) | `AsyncClient`, bounded concurrency | robot | no |
| [10_fulfil_orders.py](10_fulfil_orders.py) | A warehouse robot | robot | with `--apply` |
| [11_errors.py](11_errors.py) | Exceptions | robot | no |

Robot examples read `RUSTCOMMERCE_URL`, `RUSTCOMMERCE_ROBOT_ID`, `RUSTCOMMERCE_ROBOT_KID` and
`RUSTCOMMERCE_ROBOT_KEY_FILE` (see the [project README](../README.md)). Examples 03, 04 and 08
use your own account: sign in first with `rustcommerce login`.

Try the ones that write on a test or sandbox server first: accounting records are never
deleted.
