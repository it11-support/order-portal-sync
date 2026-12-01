from dotenv import load_dotenv

from jobs.base_sync import BaseSync

load_dotenv()


def get_db_connection():
    return BaseSync().connect_mssql(
        login_timeout=10,
        timeout=30,
    )