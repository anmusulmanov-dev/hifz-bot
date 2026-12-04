"""Servislar holatini kuzatish va adminga ogohlantirish.

Bot har daqiqada tajvid servisi va Mini App'ni tekshiradi hamda Redis'ga yurak urishini (heartbeat) yozadi.
Mini App esa botning yurak urishini kuzatadi — shunda bot o'zi yiqilsa ham admin xabar oladi.
Ketma-ket FAIL_AFTER marta muvaffaqiyatsiz bo'lsa — "ishlamayapti", keyin birinchi muvaffaqiyatda — "tiklandi".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

FAIL_AFTER = 3
HEARTBEAT_KEY = "hifz:bot:heartbeat"
HEARTBEAT_TTL = 180

NAMES = {"tajweed": "Tajvid servisi", "webapp": "Mini App", "bot": "Bot"}


@dataclass
class Monitor:
    """Bitta servis holati: check(ok) → "down" | "up" | None (o'zgarish yo'q)."""

    name: str
    fails: int = 0
    down: bool = False

    def check(self, ok: bool) -> str | None:
        if ok:
            self.fails = 0
            if self.down:
                self.down = False
                return "up"
            return None
        self.fails += 1
        if not self.down and self.fails >= FAIL_AFTER:
            self.down = True
            return "down"
        return None


def alert_text(name: str, event: str) -> str:
    title = NAMES.get(name, name)
    if event == "down":
        return f"🔴 {title} ishlamayapti ({FAIL_AFTER} daqiqa ketma-ket javob yo'q). Server: docker compose ps"
    return f"🟢 {title} qayta ishlayapti."


@dataclass
class Monitors:
    items: dict[str, Monitor] = field(default_factory=dict)

    def check(self, name: str, ok: bool) -> str | None:
        m = self.items.setdefault(name, Monitor(name))
        ev = m.check(ok)
        if ev:
            log.warning("monitor %s: %s", name, ev)
        return ev
