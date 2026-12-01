import os

import redis

PREFIX = "order-portal:v1"

CACHE_PATTERNS = {
    "customers": (
        "customer:activity:*",
        "customer:suggested:*",
        "salesperson:*",
        "dashboard:*",
    ),
    "products": (
        "product:*",
        "customer:suggested:*",
        "dashboard:*",
    ),
    "subgroups": (
        "customer:suggested:*",
    ),
    "sales_invoices": (
        "customer:activity:*",
        "customer:purchased:*",
        "customer:suggested:*",
        "pricing:customer:*",
        "pricing:refresh:*",
        "dashboard:*",
    ),
    "retur_invoices": (
        "dashboard:*",
    ),
    "item_prices": (
        "pricing:pricelist:*",
    ),
    "customer_item_prices": (
        "pricing:customer:*",
        "pricing:refresh:*",
    ),
    "sales_persons": (
        "salesperson:*",
    ),
}


class CacheInvalidation:
    def __init__(self):
        self.client = redis.Redis.from_url(
            os.getenv(
                "REDIS_URL",
                "redis://127.0.0.1:6379",
            ),
            socket_connect_timeout=3,
            socket_timeout=3,
        )

    def invalidate_pattern(self, pattern):
        deleted = 0
        batch = []

        for key in self.client.scan_iter(
            match=f"{PREFIX}:{pattern}",
            count=500,
        ):
            batch.append(key)

            if len(batch) >= 500:
                deleted += self.client.unlink(*batch)
                batch.clear()

        if batch:
            deleted += self.client.unlink(*batch)

        return deleted

    def invalidate_job(self, job_name):
        patterns = CACHE_PATTERNS.get(job_name, ())
        deleted = 0

        for pattern in patterns:
            deleted += self.invalidate_pattern(pattern)

        print(
            f"[REDIS] {job_name}: "
            f"{deleted} cache keys invalidated.",
            flush=True,
        )

        return deleted

    def close(self):
        self.client.close()