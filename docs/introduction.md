# Introduction

`rustcommerce` is a Python client for the RustCommerce API.

It does not ship a list of endpoints. When it runs, it reads the server's OpenAPI description
and offers what that description names, so a new endpoint of the server is usable with no new
release of the library. `rcom`, the command-line client of RustCommerce, works the same way.

- Two clients with the same surface: `Client` and `AsyncClient`.
- Two kinds of account: a robot, or a person who approves the client.
- Safe by default: verified TLS, idempotency keys, bounded retries.

The changes of each version are listed in the
[changelog](https://github.com/RustCommerce/RustCommerce-API-Wrapper/blob/main/CHANGELOG.md).
