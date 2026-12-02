#!/bin/sh
# PostgreSQL backup: pg_dump (custom format) → /backups, BACKUP_KEEP_DAYS kundan eskilari o'chiriladi.
# backup konteynerida cron orqali har kuni ishlaydi; qo'lda: docker compose exec backup /scripts/backup.sh
set -eu

KEEP_DAYS="${BACKUP_KEEP_DAYS:-7}"
DIR=/backups
STAMP="$(date +%Y%m%d_%H%M%S)"
FILE="$DIR/hifz_${STAMP}.dump"

mkdir -p "$DIR"
pg_dump -h postgres -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$FILE.tmp"
mv "$FILE.tmp" "$FILE"
echo "$(date -Iseconds) backup ok: $FILE ($(du -h "$FILE" | cut -f1))"

# eski backup'lar (faqat shu skript yaratgan fayllar)
find "$DIR" -maxdepth 1 -name 'hifz_*.dump' -type f -mtime +"$((KEEP_DAYS - 1))" -print -delete
