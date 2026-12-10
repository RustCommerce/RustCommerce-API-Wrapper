# Getting started

## Install {#install}

Python 3.11 or later.

```sh
pip install rustcommerce
```

To sign in with your own account, add the keyring extra:

```sh
pip install "rustcommerce[keyring]"
```

## First call {#first-call}

A robot account is the usual way for a program. Make its key, register the public part on a
robot in the back-office, and have it approved:

```sh
rustcommerce keygen --out robot.key
```

Then give the client the address of the server and the robot:

```sh
export RUSTCOMMERCE_URL=https://shop.example.com
export RUSTCOMMERCE_ROBOT_ID=...
export RUSTCOMMERCE_ROBOT_KID=...
export RUSTCOMMERCE_ROBOT_KEY_FILE=robot.key
```

```python
from rustcommerce import Client, RobotAuth

with Client(auth=RobotAuth.from_env()) as rc:
    print(rc.whoami().scopes)
    for product in rc.products.list():
        print(product.sku)
```

The address must be exactly the public address of the server: the robot's signature names it.

## Examples {#examples}

Runnable programs are in the
[examples directory](https://github.com/RustCommerce/RustCommerce-API-Wrapper/tree/main/examples).
Try those that write on a test or sandbox server first.
