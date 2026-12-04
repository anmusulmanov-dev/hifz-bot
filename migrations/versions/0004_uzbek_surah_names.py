"""Uzbek surah names (data migration)

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from bot.texts.surah_names_uz import SURAH_NAMES_UZ

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # surahs bo'sh bo'lsa (import hali qilinmagan) hech narsa o'zgarmaydi; import ham shu ro'yxatdan oladi
    stmt = sa.text("UPDATE surahs SET name_uz = :name WHERE id = :id")
    for i, name in enumerate(SURAH_NAMES_UZ, start=1):
        op.execute(stmt.bindparams(name=name, id=i))


def downgrade() -> None:
    pass  # eski transliteratsiya (Tanzil tname) qayta import bilan tiklanadi
