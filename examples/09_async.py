"""Several calls at once with the asynchronous client. Changes nothing.

    python examples/09_async.py
"""

import asyncio

from rustcommerce import AsyncClient, RobotAuth


async def main() -> None:
    async with AsyncClient(auth=RobotAuth.from_env()) as rc:
        first = await rc.products.list(per_page=10)
        # Bound the concurrency: the server limits how fast one account may call.
        gate = asyncio.Semaphore(4)

        async def detail(product_id: str) -> str:
            async with gate:
                product = await rc.products.get(product_id)
            return f"{product.sku or product.id}: version {product.version}"

        for line in await asyncio.gather(*(detail(item.id) for item in first.items)):
            print(line)

        count = 0
        async for _ in rc.products.list(per_page=100):
            count += 1
        print(count, "products in all")


if __name__ == "__main__":
    asyncio.run(main())
