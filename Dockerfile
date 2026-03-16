FROM python:3.11-slim

WORKDIR /app

# Instalar dependencias del sistema
RUN apt-get update && apt-get install -y --no-install-recommends \
    libxml2-dev libxslt-dev && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Crear directorio de datos
RUN mkdir -p /app/data

ENV PORT=8001
EXPOSE 8001

CMD uvicorn backend.main:app --host 0.0.0.0 --port ${PORT}
