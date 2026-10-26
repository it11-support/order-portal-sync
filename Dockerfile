FROM python:3.12-slim

# Menentukan folder kerja di dalam kontainer
WORKDIR /app

# Menghindari buffering agar log Python langsung muncul di terminal secara real-time
ENV PYTHONUNBUFFERED=1 \
    LANG=C.UTF-8

# Instal dependensi sistem minimal untuk FreeTDS (diperlukan oleh pymssql)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libc6-dev \
    freetds-dev \
    freetds-bin \
    unixodbc-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*



COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# FastAPI port
EXPOSE 8000

# Jalankan skrip utama menggunakan mode unbuffered (-u)
CMD ["sh", "-c", "python -u main.py & exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
