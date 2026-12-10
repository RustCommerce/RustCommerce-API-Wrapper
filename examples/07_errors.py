"""Handle refusals. Changes nothing.

The client already retries ``429`` and, for safe requests, ``502``-``504``.

    python examples/07_errors.py
"""

import uuid

from rustcommerce import (
    ApiError,
    Client,
    NotFound,
    PermissionDenied,
    RateLimited,
    RobotAuth,
    TransportError,
    UnknownOperation,
)


def main() -> None:
    with Client(auth=RobotAuth.from_env()) as rc:
        try:
            rc.products.get(str(uuid.uuid4()))
        except NotFound as error:
            print("not found:", error.code)
        except PermissionDenied:
            print("this account may not read products")
        except RateLimited as error:
            print("still limited after retries; wait", error.retry_after, "seconds")
        except TransportError as error:
            print("no answer:", error)
        except ApiError as error:  # every other refusal
            print(error.status, error.code, error.detail, error.request_id)

        # What your permissions do not open does not exist for you.
        try:
            rc.orders.list()
        except UnknownOperation as error:
            print(error)
        except ApiError as error:
            print(error)


if __name__ == "__main__":
    main()
