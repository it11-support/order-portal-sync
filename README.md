# Order Portal Sync — SAP Business One

Layanan Python untuk sinkronisasi data SAP Business One (Microsoft SQL Server) ke PostgreSQL Order Portal, sekaligus menyediakan API pengecekan harga, stok, dan kondisi inventory.

Repository: https://github.com/it11-support/order-portal-sync

## Struktur proyek

```text
order-portal-sync/
├── main.py                   # Scheduler job sinkronisasi
├── jobs/
│   ├── base_sync.py          # Koneksi, extraction, transform dan upsert
│   ├── cache_invalidation.py # Invalidasi cache Redis
│   ├── subgroups.py
│   ├── customers.py
│   ├── products.py
│   ├── sales_invoices.py
│   ├── retur_invoices.py
│   ├── customer_item_prices.py
│   ├── sales_persons.py
│   ├── price_lists.py
│   ├── dtw_orders.py
│   └── sync_orders.py
├── app/
│   ├── main.py               # FastAPI
│   ├── controllers/
│   └── middleware/
├── requirements.txt
├── Dockerfile
└── docker-compose.yml
```

## 1. Persyaratan

- Docker dan Docker Compose, atau Python 3.12 untuk menjalankan manual.
- Akses SQL Server SAP Business One.
- PostgreSQL dengan schema Order Portal yang sudah tersedia.
- Redis yang sama dengan backend Order Portal.
- Docker network eksternal `order-portal_default`.
- Akses ke folder DTW jika job verifikasi folder DTW digunakan.

## 2. Instalasi dan konfigurasi

```bash
git clone https://github.com/it11-support/order-portal-sync.git
cd order-portal-sync
```

Buat file `.env` di root repository:

```dotenv
MSSQL_SERVER=YOUR_SAP_SQL_SERVER
MSSQL_PORT=1433
MSSQL_DATABASE=YOUR_SAP_COMPANY_DATABASE
MSSQL_USER=YOUR_SQL_USER
MSSQL_PASSWORD=YOUR_SQL_PASSWORD

POSTGRES_HOST=YOUR_POSTGRES_HOST
POSTGRES_PORT=5432
POSTGRES_DB=YOUR_POSTGRES_DB
POSTGRES_USER=YOUR_POSTGRES_USER
POSTGRES_PASSWORD=YOUR_POSTGRES_PASSWORD

REDIS_URL=redis://YOUR_REDIS_HOST:6379
SERVICE_TOKEN=YOUR_SECURE_SERVICE_TOKEN
SYNC_INTERVAL=600
TZ=Asia/Makassar
```

Sesuaikan hostname dengan jaringan deployment. Untuk container, localhost mengarah ke container itu sendiri, bukan host atau container lain. Gunakan database dan Redis yang sama dengan Order Portal.

Nilai SERVICE_TOKEN harus sama dengan SAP_SERVICE_TOKEN pada backend Order Portal. Gunakan akun SQL Server dengan akses baca yang diperlukan. Jangan commit .env atau credential ke Git.

## 3. Menjalankan dengan Docker

Pastikan external network tersedia:

```bash
docker network inspect order-portal_default
```

Jika network belum tersedia, buat melalui deployment jaringan Order Portal atau koordinasikan konfigurasi network terlebih dahulu.

Jalankan:

```bash
docker compose up -d --build
docker compose logs -f sync
```

Container `order_portal_sync` menjalankan scheduler Python dan FastAPI pada port 8000. Kebijakan restart: unless-stopped.

### Akses folder DTW

Job dtw_orders.py menggunakan path /home/dtw. Compose existing belum memasang folder tersebut ke container. Jika job ini digunakan, tambahkan bind mount berikut pada bagian volumes service sync setelah memastikan folder host memang merupakan share DTW yang digunakan:

```yaml
volumes:
  - .:/app
  - /home/dtw:/home/dtw
```

Pastikan akun container memiliki izin yang diperlukan. Koordinasikan dengan DTW worker Windows agar tidak ada dua proses yang memindahkan folder order yang sama secara bersamaan.

## 4. Menjalankan manual

Gunakan environment Python 3.12:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -u main.py
```

Jalankan API di terminal terpisah:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --env-file .env
```

Jangan menjalankan scheduler manual bersamaan dengan scheduler Docker yang mengakses database dan antrean DTW yang sama.

## 5. Job sinkronisasi

| Job | Fungsi |
|---|---|
| subgroups | Sinkronisasi subkelompok produk |
| customers | Data pelanggan |
| products | Data produk |
| sales_invoices | Riwayat faktur penjualan |
| retur_invoices | Riwayat retur |
| customer_item_prices | Harga produk customer |
| sales_persons | Data salesperson |
| price_lists | Master price list |
| dtw_orders | Verifikasi hasil import folder DTW |
| sync_orders | Sinkronisasi Sales Order dan faktur berdasarkan U_PortalRef |

Seluruh job di atas dijalankan saat startup dan diulang berdasarkan SYNC_INTERVAL.

| SYNC_INTERVAL | Interval |
|---|---|
| 60 | 1 menit |
| 300 | 5 menit |
| 600 (default) | 10 menit |
| 900 | 15 menit |

Interval menggunakan satuan detik dan dihitung setelah job selesai. Job berjalan berurutan; durasi eksekusi job lain dapat menyebabkan keterlambatan. Job yang gagal dijadwalkan retry setelah paling lama 60 detik sebelum memperhitungkan waktu antrean scheduler.

## 6. FastAPI

URL lokal: http://localhost:8000

| Method | Endpoint | Fungsi |
|---|---|---|
| GET | /api/price?cardcode=CODE&itemcode=CODE | Cek harga customer |
| GET | /api/stock?itemcode=CODE | Cek stok |
| GET | /api/inventory-health | Analisis inventory |
| GET | /docs | Dokumentasi OpenAPI |

Endpoint bisnis menggunakan header X-Service-Token sesuai SERVICE_TOKEN.

Contoh:

```bash
curl -H "X-Service-Token: YOUR_SERVICE_TOKEN" \
  "http://localhost:8000/api/stock?itemcode=73000168"
```

Batasi akses port 8000 pada jaringan internal atau reverse proxy yang sesuai.

## 7. Integrasi DTW dan status pesanan

1. Order Portal membuat CSV dan menyimpan ID order pada U_PortalRef.
2. Windows DTW worker mengimpor CSV menjadi SAP Sales Order.
3. sync_orders.py membaca ORDR dan faktur terkait, termasuk hubungan melalui delivery.
4. Data SAP dan status ditulis ke portal_requests.
5. dtw_orders.py memverifikasi folder processing yang memiliki marker State=awaiting-verification. Folder dipindah ke completed jika ditemukan tepat satu Sales Order dan folder tujuan belum ada.

Order dengan prefix ORD- dan ORD-SH- dipadankan berdasarkan U_PortalRef yang utuh.

Status mengikuti pembatalan SAP, faktur aktif, dan aturan status existing. Referensi ambigu yang tidak memiliki tepat satu dokumen aktif dilewati atau ditandai untuk review.

## 8. Redis dan cache

Setelah job berhasil melakukan perubahan pada PostgreSQL, scheduler memanggil cache_invalidation.py untuk menghapus cache terkait. Kegagalan Redis dijadwalkan ulang selama proses masih berjalan.

Catatan implementasi saat ini: mapping invalidasi belum mencakup sync_orders dan price_lists (mapping masih bernama item_prices). Karena itu badge order dan cache price list bisa terlambat diperbarui hingga TTL habis. Sesuaikan mapping dengan cache key backend sebelum mengandalkan invalidasi langsung.

## 9. Operasional dan troubleshooting

```bash
docker compose ps
docker compose logs --tail=100 sync
docker compose restart sync
docker compose down
```

- Koneksi SAP gagal: periksa server, port, credential, dan jaringan SQL Server.
- PostgreSQL gagal: periksa credential, network, schema dan migration Order Portal.
- API 401: periksa kesesuaian SERVICE_TOKEN dengan SAP_SERVICE_TOKEN.
- Processing directory not found: periksa bind mount /home/dtw.
- REVIEW atau referensi duplikat: verifikasi dokumen SAP sebelum melakukan import ulang.
- Badge terlambat: periksa invalidasi Redis, TTL dan refresh frontend.
- Scheduler berhenti tetapi API masih hidup: cek log scheduler. Dockerfile menjalankan scheduler sebagai proses background sehingga status container saja belum membuktikan kedua proses sehat.

Catatan kompatibilitas schema: sync_orders.py pada repository saat ini masih memakai filter pr.kind = 'order'. Jika kolom kind dihapus dari PostgreSQL, sesuaikan job tersebut dan pastikan data quote lama tidak ikut diproses.

Dokumentasi ini mengikuti konfigurasi dan kode branch main. Nilai credential merupakan placeholder; deployment dan perubahan database harus diuji sesuai lingkungan server.
