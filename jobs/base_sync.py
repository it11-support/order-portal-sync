import os
import traceback

import pymssql
import psycopg2
from psycopg2.extras import execute_values

class BaseSync:
    def __init__(self):
        self.company_id = os.getenv("MSSQL_DATABASE")

        self.mssql_config = {
            "server": os.getenv("MSSQL_SERVER"),
            "port": int(os.getenv("MSSQL_PORT", 1433)),
            "database": self.company_id,
            "user": os.getenv("MSSQL_USER"),
            "password": os.getenv("MSSQL_PASSWORD"),
            "charset": "UTF-8",
            "tds_version": "7.0",
        }

        self.pg_config = {
            "host": os.getenv("POSTGRES_HOST"),
            "port": int(os.getenv("POSTGRES_PORT", 5432)),
            "database": os.getenv("POSTGRES_DB"),
            "user": os.getenv("POSTGRES_USER"),
            "password": os.getenv("POSTGRES_PASSWORD"),
        }

    def execute_sync(
        self,
        job_name,
        extract_query,
        target_upsert_query,
        transform_func,
    ):
        mssql_conn = None
        mssql_cursor = None
        pg_conn = None
        pg_cursor = None
        stage = "initialization"

        try:
            stage = "mssql_connect"
            print(f"[{job_name}] Connecting to SAP B1...", flush=True)

            mssql_conn = self.connect_mssql(
                login_timeout=15,
                timeout=180,
            )
            mssql_cursor = mssql_conn.cursor(as_dict=True)

            stage = "mssql_execute"
            print(f"[{job_name}] Executing extraction query...", flush=True)
            mssql_cursor.execute(extract_query)

            stage = "mssql_fetch"
            rows = mssql_cursor.fetchall()

            print(f"[{job_name}] Extracted {len(rows)} rows.", flush=True)

            if not rows:
                return 0

            stage = "transform"
            formatted_data = transform_func(rows)
            
            if not formatted_data:
                return 0
            
            stage = "postgres_connect"
            print(f"[{job_name}] Connecting to PostgreSQL...", flush=True)
            pg_conn = self.connect_postgres(
                connect_timeout=15,
            )
            pg_conn.set_client_encoding("UTF8")
            pg_cursor = pg_conn.cursor()

            print(f"[{job_name}] PostgreSQL client encoding: {pg_conn.encoding}")

            stage = "postgres_upsert"
            print(f"[{job_name}] UPSERT {len(formatted_data)} rows...", flush=True)

            affected = self.upsert_batches(
                pg_cursor,
                target_upsert_query,
                formatted_data,
            )

            stage = "postgres_commit"
            pg_conn.commit()

            unchanged = len(formatted_data) - affected

            print(
                f"[{job_name}] Sync completed. "
                f"Total: {len(formatted_data)}, "
                f"Changed: {affected}, "
                f"Unchanged: {unchanged}",
                flush=True,
            )

            return affected

        except Exception:
            if pg_conn:
                pg_conn.rollback()

            print(
                f"[{job_name}] FAILED at stage: {stage}",
                flush=True,
            )
            traceback.print_exc()
            raise

        finally:
            if mssql_cursor:
                mssql_cursor.close()
            if mssql_conn:
                mssql_conn.close()
            if pg_cursor:
                pg_cursor.close()
            if pg_conn:
                pg_conn.close()

    def connect_postgres(self, **kwargs):
        conn = psycopg2.connect(**self.pg_config, **kwargs)
        try:
            conn.set_client_encoding("UTF8")
            return conn
        except Exception:
            conn.close()
            raise

    def connect_mssql(self, **kwargs):
        config = {**self.mssql_config, **kwargs}
        return pymssql.connect(**config)

    def upsert_batches(
        self,
        cursor,
        query,
        data,
        batch_size=1000,
    ):
        affected = 0

        for offset in range(0, len(data), batch_size):
            batch = data[offset:offset + batch_size]

            execute_values(
                cursor,
                query,
                batch,
                page_size=batch_size,
            )

            affected += cursor.rowcount

        return affected