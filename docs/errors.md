# Errors and safety

## Exceptions {#exceptions}

Every refusal of the server is an `ApiError` with `status`, `code`, `title`, `detail`,
`retry_after` and `request_id`.

| Exception | Status |
|---|---|
| `AuthError` | 401 |
| `PermissionDenied` | 403 |
| `NotFound` | 404 |
| `Conflict` | 409, 412, 428 |
| `ValidationError` | 400, 413, 415, 422 |
| `RateLimited` | 429 |
| `ServerError` | 5xx |

Without an answer, you get a `TransportError`. A name your account does not have raises
`UnknownOperation`, and a misspelt argument raises `TypeError` before anything is sent.

## Certificates {#certificates}

The certificate of the server is always verified, and cannot be switched off. A private
authority is added with `ca_file=` (`--ca-file` on the command line).

Python 3.13 and later also check that certificates are well formed. An old authority that
lacks the `keyCertSign` key usage then fails, and the error says so. The best fix is to issue
the authority again. Otherwise `strict_tls=False` (`--no-strict-tls`) relaxes only that check:
the chain, the dates and the name of the server are still verified.

```python
Client(url, ca_file="ca.pem", strict_tls=False)
```

## Retries {#retries}

Three attempts. `429` is always retried. `502`, `503`, `504` and network failures are only
retried for reads and for requests that carry an idempotency key. Uploads are never retried.

## Idempotency {#idempotency}

`POST`, `PATCH` and `DELETE` get an `Idempotency-Key`, the same for every attempt of one call.
Pass your own to make a retry of your program safe too.

## Protected client {#protected}

`Client(protected=True)` refuses every change outside a block that allows it:

```python
with rc.allow_writes():
    rc.products.delete(product_id)
```

## Deprecated operations {#deprecation}

When the server announces that an operation is going away, the client emits an
`ApiDeprecationWarning` with the end date when there is one.
