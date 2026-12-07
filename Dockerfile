# CiteBot container image.
# Persistent data (SQLite, Chroma vectors, uploads, the embedding model cache)
# lives in /app/data: mount a persistent disk/volume there.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
COPY scripts ./scripts
COPY demo ./demo

RUN useradd --create-home citebot && mkdir -p /app/data && chown -R citebot /app/data
USER citebot

EXPOSE 8000

# --proxy-headers so rate limiting sees the visitor's IP behind Render/Railway's proxy.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
