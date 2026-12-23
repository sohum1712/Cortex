FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    EMBED_CACHE_DIR=/app/.model_cache DATA_DIR=/app/data \
    TRUST_PROXY=1 COOKIE_SECURE=true

WORKDIR /app

# OCR for scanned PDFs
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Bake the embedding model into the image so the first request is fast
RUN python -m core.embeddings && mkdir -p /app/data \
    && useradd --create-home cortex && chown -R cortex /app

USER cortex
EXPOSE 5000
CMD ["gunicorn", "-c", "gunicorn.conf.py", "wsgi:application"]
