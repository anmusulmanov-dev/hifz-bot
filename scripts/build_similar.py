"""O'xshash oyatlar jadvalini (similar_ayahs) qayta hisoblash. Qur'on importidan keyin bir marta:

docker compose run --rm bot python -m scripts.build_similar
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.config import get_settings
from bot.db.models import Ayah, SimilarAyah
from bot.db.session import make_engine, make_sessionmaker
from bot.services.similar import find_similar

log = logging.getLogger("similar")


async def main() -> None:
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
    engine = make_engine(get_settings().database_url)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        rows = (await s.execute(select(Ayah.id, Ayah.text_simple).order_by(Ayah.id))).all()
        t0 = time.time()
        pairs = find_similar((r.id, r.text_simple) for r in rows)
        log.info("%d pairs for %d ayahs in %.0fs", len(pairs), len({a for a, _, _ in pairs}), time.time() - t0)
        await s.execute(delete(SimilarAyah))
        for i in range(0, len(pairs), 2000):
            batch = [{"ayah_id": a, "other_id": b, "score": sc} for a, b, sc in pairs[i : i + 2000]]
            await s.execute(insert(SimilarAyah).values(batch).on_conflict_do_nothing())
        await s.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
