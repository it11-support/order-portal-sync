import os
import pymssql
import psycopg2
from psycopg2.extras import execute_values

class BaseSync:
    def __init__(self):
        # 1. Konfigurasi Koneksi SAP B1 (MSSQL via pymssql)
        self.mssql_config = {
            'server': os.getenv('MSSQL_SERVER'),
            'port': int(os.getenv('MSSQL_PORT', 1433)),
            'database': os.getenv('MSSQL_DATABASE'),
            'user': os.getenv('MSSQL_USER'),
            'password': os.getenv('MSSQL_PASSWORD'),
            'charset': 'utf8',
            'tds_version': '7.0'
        }
        
        # 2. Konfigurasi Koneksi PostgreSQL Terpisah (via Jaringan Docker)
        self.pg_config = {
            'host': os.getenv('POSTGRES_HOST'),
            'port': int(os.getenv('POSTGRES_PORT', 5432)),
            'database': os.getenv('POSTGRES_DB'),
            'user': os.getenv('POSTGRES_USER'),
            'password': os.getenv('POSTGRES_PASSWORD')
        }

    def execute_sync(self, job_name, extract_query, target_upsert_query, transform_func):
        """
        Fungsi inti (reusable) untuk mengekstrak data dari SAP B1, 
        mentransformasikan bentuknya, dan melakukan UPSERT ke PostgreSQL.
        """
        mssql_conn = None
        pg_conn = None
        
        try:
            print(f"[{job_name}] Menghubungkan ke database sumber (SAP B1)...")
            
            # Ekstraksi dari SAP B1 menggunakan format dictionary (as_dict=True)
            mssql_conn = pymssql.connect(**self.mssql_config)
            mssql_cursor = mssql_conn.cursor(as_dict=True)
            
            print(f"[{job_name}] Mengeksekusi query ekstraksi...")
            mssql_cursor.execute(extract_query)
            rows = mssql_cursor.fetchall()
            
            if not rows:
                print(f"[{job_name}] Selesai: Tidak ada data ditemukan di SAP B1.")
                return
                
            print(f"[{job_name}] Berhasil menarik {len(rows)} data dari SAP B1.")

            # Transformasi data lewat fungsi kustom yang dikirim oleh modul job
            print(f"[{job_name}] Memproses pemetaan data kolom...")
            formatted_data = transform_func(rows)

            print(f"[{job_name}] Menghubungkan ke database tujuan (PostgreSQL)...")
            pg_conn = psycopg2.connect(**self.pg_config)
            pg_cursor = pg_conn.cursor()
            
            print(f"[{job_name}] Menjalankan proses UPSERT batch ke PostgreSQL...")
            # execute_values memproses ribuan data sekaligus dalam satu paket transmisi
            execute_values(pg_cursor, target_upsert_query, formatted_data)
            pg_conn.commit()
            
            print(f"[{job_name}] Sukses! Data berhasil diperbarui di PostgreSQL.")

        except Exception as e:
            # Batalkan transaksi di Postgres jika di tengah jalan terjadi error
            if pg_conn:
                pg_conn.rollback()
            print(f"❌ [{job_name}] Terjadi kegagalan proses sinkronisasi: {str(e)}")
            # Melempar kembali error agar main.py tahu bahwa proses gagal dan harus dihentikan
            raise e
            
        finally:
            # Memastikan semua koneksi database ditutup dengan aman
            if mssql_conn:
                mssql_cursor.close()
                mssql_conn.close()
            if pg_conn:
                pg_cursor.close()
                pg_conn.close()
