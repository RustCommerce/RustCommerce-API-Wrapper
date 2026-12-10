# Examples

| File | Shows | Writes |
|---|---|---|
| [01_quickstart.py](01_quickstart.py) | Robot sign-in, lists and pages | no |
| [02_manage_products.py](02_manage_products.py) | Create, find by SKU, change with a version, delete | with `--apply` |
| [03_async.py](03_async.py) | `AsyncClient`, bounded concurrency | no |
| [04_fulfil_orders.py](04_fulfil_orders.py) | A warehouse robot | with `--apply` |
| [05_sign_in_as_yourself.py](05_sign_in_as_yourself.py) | Your own account, in the OS keyring | no |
| [06_files.py](06_files.py) | Upload a picture, save an export | with `--image` |
| [07_errors.py](07_errors.py) | Exceptions | no |

Robot examples read `RUSTCOMMERCE_URL`, `RUSTCOMMERCE_ROBOT_ID`, `RUSTCOMMERCE_ROBOT_KID`
and `RUSTCOMMERCE_ROBOT_KEY_FILE` (see the [project README](../README.md)).

Try the ones that write on a test or sandbox server first: accounting records are never
deleted.
