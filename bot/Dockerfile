# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_DEFAULT_TIMEOUT=30 PIP_RETRIES=10 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY bot/requirements.txt /app/bot/requirements.txt
# pip keshi server diskida saqlanadi: keyingi build'da faqat yangi paketlar yuklanadi
RUN --mount=type=cache,target=/root/.cache/pip pip install -r /app/bot/requirements.txt

COPY alembic.ini /app/
COPY migrations /app/migrations
COPY scripts /app/scripts
COPY bot /app/bot
COPY webapp /app/webapp

RUN useradd --create-home --uid 10001 app
USER app
# migratsiyalar har ishga tushishda qo'llanadi (idempotent)
CMD ["sh", "-c", "alembic upgrade head && python -m bot.main"]
