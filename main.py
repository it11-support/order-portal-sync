import time
import os
from jobs import (
    subgroups,
    customers,
    products,
    sales_invoices,
    retur_invoices,
    customer_item_prices,
    price_lists,
    sales_persons,
    dtw_orders,
    sync_orders
)

from jobs.replenishment import sync as replenishment
from jobs.replenishment import policy as replenishment_policy

from dotenv import load_dotenv

from jobs.cache_invalidation import CacheInvalidation

load_dotenv()

JOBS = (
    subgroups,
    customers,
    products,
    sales_invoices,
    retur_invoices,
    customer_item_prices,
    sales_persons,
    price_lists,
    dtw_orders,
    sync_orders,
    replenishment,
    replenishment_policy
)

SYNC_INTERVAL = max(
    1,
    int(os.getenv("SYNC_INTERVAL", "600")),
)


def main():
    cache = CacheInvalidation()
    pending_invalidations = set()

    def invalidate_pending():
        for job_name in tuple(pending_invalidations):
            try:
                cache.invalidate_job(job_name)
                pending_invalidations.discard(job_name)

            except Exception as error:
                print(
                    f"[REDIS] {job_name} invalidation failed: "
                    f"{error}. Will retry.",
                    flush=True,
                )

    try:
        while True:
            invalidate_pending()

            for job in JOBS:
                job_name = (
                    "replenishment"
                    if job is replenishment
                    else job.__name__.split(".")[-1]
                )

                try:
                    affected = job.sync()

                    if affected and affected > 0:
                        pending_invalidations.add(job_name)

                except Exception as error:
                    print(
                        f"[{job_name}] Sync failed: {error}",
                        flush=True,
                    )
                    continue

                invalidate_pending()

            time.sleep(SYNC_INTERVAL)

    finally:
        cache.close()


if __name__ == "__main__":
    main()