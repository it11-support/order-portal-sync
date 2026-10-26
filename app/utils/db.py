import os
import pymssql
from dotenv import load_dotenv

load_dotenv()

def get_db_connection():
    try:
        conn = pymssql.connect(
            server=os.getenv("MSSQL_SERVER"),
            port=int(os.getenv("MSSQL_PORT", 1433)),
            user=os.getenv("MSSQL_USER"),
            password=os.getenv("MSSQL_PASSWORD"),
            database=os.getenv("MSSQL_DATABASE"),
            charset="utf8",
            tds_version="7.0"
        )
        return conn

    except pymssql.Error as e:
        print("Database connection failed:", e)
        raise