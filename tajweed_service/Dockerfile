# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_DEFAULT_TIMEOUT=30 PIP_RETRIES=10 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY tajweed_service/requirements.txt /app/tajweed_service/requirements.txt
# pip keshi server diskida saqlanadi: keyingi build'da faqat yangi paketlar yuklanadi
RUN --mount=type=cache,target=/root/.cache/pip pip install -r /app/tajweed_service/requirements.txt

# Model build paytida yuklanadi (git'da saqlanmaydi)
COPY scripts/download_model.py /app/scripts/download_model.py
RUN python /app/scripts/download_model.py --dest /app/tajweed_service/models

# Ovoz bo'yicha qidirish indeksi (6236 oyatning fonetik yozuvi) — faqat search.py o'zgarsa qayta yasaladi
COPY tajweed_service/__init__.py tajweed_service/quran_meta.py tajweed_service/search.py /app/tajweed_service/
RUN python -m tajweed_service.search build

COPY tajweed_service /app/tajweed_service
COPY scripts /app/scripts

RUN useradd --create-home --uid 10001 app
USER app
EXPOSE 8000
CMD ["uvicorn", "tajweed_service.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
