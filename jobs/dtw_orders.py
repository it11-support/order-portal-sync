from pathlib import Path

from jobs.base_sync import BaseSync

ROOT = Path("/home/dtw")
PROCESSING = ROOT / "processing"
COMPLETED = ROOT / "completed"


class DtwOrderSync(BaseSync):
    def sync(self):
        if not PROCESSING.is_dir():
            raise RuntimeError(
                f"Processing directory not found: {PROCESSING}"
            )

        COMPLETED.mkdir(parents=True, exist_ok=True)

        orders = sorted(
            folder
            for folder in PROCESSING.iterdir()
            if folder.is_dir()
        )

        if not orders:
            print("[dtw_orders] No orders to verify.", flush=True)
            return

        with self.connect_mssql() as conn:
            cursor = conn.cursor(as_dict=True)

            try:
                for folder in orders:
                    order_id = folder.name
                    marker = folder / ".dtw-attempted"

                    if not marker.is_file():
                        continue

                    marker_text = marker.read_text(
                        encoding="utf-8-sig",
                        errors="replace",
                    )

                    # Pastikan DTW sudah selesai
                    if "State=awaiting-verification" not in marker_text:
                        print(
                            f"[dtw_orders] WAIT {order_id}: "
                            "DTW not finalized",
                            flush=True,
                        )
                        continue

                    cursor.execute(
                        """
                        SELECT DocEntry, DocNum
                        FROM ORDR
                        WHERE U_PortalRef = %s
                        """,
                        (order_id,),
                    )

                    rows = cursor.fetchall()

                    if len(rows) != 1:
                        print(
                            f"[dtw_orders] REVIEW {order_id}: "
                            f"found {len(rows)} SAP orders",
                            flush=True,
                        )
                        continue

                    destination = COMPLETED / order_id

                    if destination.exists():
                        print(
                            f"[dtw_orders] SKIP {order_id}: "
                            "completed folder already exists",
                            flush=True,
                        )
                        continue

                    folder.rename(destination)

                    print(
                        f"[dtw_orders] COMPLETED {order_id}: "
                        f"SAP DocNum={rows[0]['DocNum']}",
                        flush=True,
                    )

            finally:
                cursor.close()


def sync():
    DtwOrderSync().sync()
