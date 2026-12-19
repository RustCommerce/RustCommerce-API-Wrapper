# Command line and editor support

## Command line {#command-line}

| Command | What it does |
|---|---|
| `rustcommerce login` | Signs in with your own account |
| `rustcommerce logout` | Ends that session |
| `rustcommerce keygen` | Makes a robot key pair |
| `rustcommerce describe` | Lists the operations, or explains one |
| `rustcommerce stubs` | Generates types for your editor |
| `rustcommerce catalog` | Checks and pushes a catalog folder ([Catalog as code](catalog.md)) |

`--url` gives the server, otherwise `RUSTCOMMERCE_URL` does.

```sh
rustcommerce describe orders
rustcommerce describe products.get
```

## Editor completion {#stubs}

The library resolves names while it runs, so an editor cannot know them. You can generate
types from your server:

```sh
rustcommerce stubs --url https://shop.example.com --out typings
```

```python
from rustcommerce_api import typed  # with typings/ on your path

rc = typed(Client(...))
```

Nothing depends on these files while the program runs. Generate them again when the server
changes.
