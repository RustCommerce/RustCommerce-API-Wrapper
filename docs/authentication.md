# Signing in

## Robot account {#robot}

`RobotAuth` signs with an Ed25519 key. It asks for a token that lives five minutes, binds it
to the key with DPoP, signs every request anew and renews the token before it ends. The key
never leaves your program.

```python
auth = RobotAuth(robot_id, key_id, private_key)  # or RobotAuth.from_env()
```

`private_key` is the content of the key file, or a PEM key. A robot only sees the operations
its scopes open, and the server may restrict the addresses it calls from.

## Your own account {#person}

Sign in once from the command line, then approve the code in the back-office:

```sh
rustcommerce login --url https://shop.example.com
```

```python
from rustcommerce import Client, KeyringStore, SessionAuth

url = "https://shop.example.com"
with Client(url, auth=SessionAuth(KeyringStore(url))) as rc:
    print(rc.whoami().email)
```

The server must have device sign-in turned on. The session is kept in the keyring of the
operating system, apart from the one of `rcom`. `rustcommerce logout` ends it.

`MemoryStore` keeps a session for the life of the program only.

## Who is calling {#whoami}

`rc.whoami()` works for both kinds of account: a robot gets `robot_id` and `scopes`, a person
their profile.
