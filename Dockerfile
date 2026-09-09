FROM python:3.11-slim

# Menentukan folder kerja di dalam kontainer
WORKDIR /app

# Menghindari buffering agar log Python langsung muncul di terminal secara real-time
ENV PYTHONUNBUFFERED=1

# Instal dependensi sistem minimal untuk FreeTDS (diperlukan oleh pymssql)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libc6-dev \
    freetds-dev \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Salin file requirements dan instal pustaka Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Salin seluruh kode proyek ke dalam kontainer
COPY main.py .
COPY jobs/ ./jobs/

# Jalankan skrip utama menggunakan mode unbuffered (-u)
CMD ["python", "-u", "main.py"]
