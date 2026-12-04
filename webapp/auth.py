"""Telegram Mini App initData tekshiruvi (core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app).

secret = HMAC_SHA256(key="WebAppData", msg=bot_token)
hash   = hex(HMAC_SHA256(key=secret, msg=data_check_string))
data_check_string — `hash` dan boshqa barcha maydonlar, kalit bo'yicha tartiblangan, "k=v" lar "\n" bilan.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

MAX_AGE = 24 * 3600


class AuthError(ValueError):
    pass


@dataclass(frozen=True)
class TgUser:
    id: int
    first_name: str | None
    username: str | None
    language_code: str | None


def _secret(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def sign(fields: dict[str, str], bot_token: str) -> str:
    """Testlar uchun: maydonlardan initData qatorini yasash."""
    from urllib.parse import urlencode

    dcs = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    h = hmac.new(_secret(bot_token), dcs.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": h})


def verify(init_data: str, bot_token: str, now: float | None = None, max_age: int = MAX_AGE) -> TgUser:
    if not init_data or not bot_token:
        raise AuthError("missing")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=False))
    received = pairs.pop("hash", "")
    if not received:
        raise AuthError("no hash")
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    expected = hmac.new(_secret(bot_token), dcs.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise AuthError("bad hash")
    try:
        auth_date = int(pairs.get("auth_date", "0"))
    except ValueError as e:
        raise AuthError("bad auth_date") from e
    if (now if now is not None else time.time()) - auth_date > max_age:
        raise AuthError("expired")
    try:
        u = json.loads(pairs.get("user", ""))
        return TgUser(int(u["id"]), u.get("first_name"), u.get("username"), u.get("language_code"))
    except (ValueError, KeyError, TypeError) as e:
        raise AuthError("bad user") from e
