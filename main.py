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
    sync_orders,
)

from jobs.replenishment import sync as replenishment
from jobs.replenishment import policy as replenishment_policy

from dotenv import load_dotenv
from jobs.cache_invalidation import CacheInvalidation

load_dotenv()


SYNC_INTERVAL = max(
    1,
    int(os.getenv("SYNC_INTERVAL", "600")),
)

REPLENISHMENT_SYNC_INTERVAL = max(
    1,
    int(os.getenv("REPLENISHMENT_SYNC_INTERVAL", "14400")),
)

REPLENISHMENT_POLICY_SYNC_INTERVAL = max(
    1,
    int(os.getenv("REPLENISHMENT_POLICY_SYNC_INTERVAL", "86400")),
)


JOBS = (
    (subgroups, SYNC_INTERVAL),
    (customers, SYNC_INTERVAL),
    (products, SYNC_INTERVAL),
    (sales_invoices, SYNC_INTERVAL),
    (retur_invoices, SYNC_INTERVAL),
    (customer_item_prices, SYNC_INTERVAL),
    (sales_persons, SYNC_INTERVAL),
    (price_lists, SYNC_INTERVAL),
    (dtw_orders, SYNC_INTERVAL),
    (sync_orders, SYNC_INTERVAL),

    (replenishment, REPLENISHMENT_SYNC_INTERVAL),
    (replenishment_policy, REPLENISHMENT_POLICY_SYNC_INTERVAL),
)


def get_job_name(job):
    if job is replenishment:
        return "replenishment"

    return job.__name__.split(".")[-1]


def main():
    cache = CacheInvalidation()
    pending_invalidations = set()

    next_runs = {
        job: 0.0
        for job, _ in JOBS
    }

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

            for job, interval in JOBS:

                if time.monotonic() < next_runs[job]:
                    continue

                job_name = get_job_name(job)

                started_at = time.monotonic()

                try:
                    affected = job.sync()

                    if affected and affected > 0:
                        pending_invalidations.add(job_name)

                    elapsed = time.monotonic() - started_at

                    print(
                        f"[{job_name}] Completed in "
                        f"{elapsed:.2f}s. "
                        f"Next run in {interval}s.",
                        flush=True,
                    )

                    next_runs[job] = (
                        time.monotonic() + interval
                    )

                except Exception as error:
                    print(
                        f"[{job_name}] Sync failed: {error}",
                        flush=True,
                    )

                    # Retry lebih cepat jika gagal
                    next_runs[job] = (
                        time.monotonic() + min(interval, 60)
                    )

                invalidate_pending()

            time.sleep(5)

    finally:
        cache.close()


if __name__ == "__main__":
    main()