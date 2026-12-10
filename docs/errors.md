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
