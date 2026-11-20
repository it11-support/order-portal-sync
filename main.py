import time
from datetime import datetime

from jobs import (
    subgroups,
    customers,
    products,
    sales_invoices,
    retur_invoices,
    sales_persons,
    price_lists,
    item_prices,
    customer_item_prices,
    dtw_orders,
    sync_invoiced_orders
)


def main():
    while True:
        for job in (
            dtw_orders,
            subgroups,
            customers,
            products,
            sales_persons,
            price_lists,
            item_prices,
            sales_invoices,
            retur_invoices,
            customer_item_prices,
            sync_invoiced_orders
        ):
            job_name = job.__name__
            started = time.time()

            print(
                f'[{datetime.now():%Y-%m-%d %H:%M:%S}] '
                f'[{job_name}] Starting sync...',
                flush=True
            )

            try:
                job.sync()

                duration = time.time() - started

                print(
                    f'[{datetime.now():%Y-%m-%d %H:%M:%S}] '
                    f'[{job_name}] Sync completed '
                    f'({duration:.2f}s)',
                    flush=True
                )

            except Exception as error:
                duration = time.time() - started

                print(
                    f'[{datetime.now():%Y-%m-%d %H:%M:%S}] '
                    f'[{job_name}] Sync failed '
                    f'({duration:.2f}s): {error}',
                    flush=True
                )

        print(
            f'[{datetime.now():%Y-%m-%d %H:%M:%S}] '
            f'All jobs completed. Sleeping 600 seconds...',
            flush=True
        )

        time.sleep(600)


if __name__ == '__main__':
    main()