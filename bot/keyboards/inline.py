from __future__ import annotations

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.config import RECITERS
from bot.i18n import t

RECITER_KEYS = list(RECITERS)
COMMON_TZ = ["Asia/Tashkent", "Asia/Samarkand", "Europe/Moscow", "Europe/Istanbul", "Asia/Dubai", "Asia/Seoul"]
TIME_PRESETS = ["04:30", "05:00", "05:30", "06:00", "07:00", "08:00", "20:00", "21:00"]
SURAHS_PER_PAGE = 24


class Onb(CallbackData, prefix="onb"):
    step: str
    value: str = ""


class SurahPick(CallbackData, prefix="sp"):
    ctx: str  # onb | set
    page: int = 0
    surah: int = 0


class Sample(CallbackData, prefix="smp"):
    idx: int


class Lesson(CallbackData, prefix="ls"):
    action: str  # start | learned | next | repeat | audio
    ayah: int = 0


class Review(CallbackData, prefix="rv"):
    action: str  # show | good | hard | fail | audio
    ayah: int


class Setting(CallbackData, prefix="st"):
    field: str
    value: str = ""


class Recite(CallbackData, prefix="rc"):
    action: str  # start | again | listen | next
    ayah: int
    mode: str  # l (yangi dars) | r (takror) | f (erkin) | k (bog'lash)
    to: int = 0  # bog'lash: oxirgi oyat


class Info(CallbackData, prefix="if"):
    rule: str


class Free(CallbackData, prefix="fr"):
    action: str  # show | listen
    ayah: int


class Confirm(CallbackData, prefix="cf"):
    what: str  # delete | reset
    yes: bool


def kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=txt, callback_data=cd) for txt, cd in row] for row in rows]
    )


# ── Onboarding ──


def start_choice() -> InlineKeyboardMarkup:
    return kb(
        [
            [(t("onb.start_juz30"), Onb(step="start", value="juz30").pack())],
            [(t("onb.start_fatiha"), Onb(step="start", value="fatiha").pack())],
            [(t("onb.start_choose"), SurahPick(ctx="onb", page=0).pack())],
        ]
    )


def surah_page(names: dict[int, str], ctx: str, page: int) -> InlineKeyboardMarkup:
    pages = -(-114 // SURAHS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    b = InlineKeyboardBuilder()
    first = page * SURAHS_PER_PAGE + 1
    for s in range(first, min(115, first + SURAHS_PER_PAGE)):
        b.button(text=f"{s}. {names.get(s, s)}", callback_data=SurahPick(ctx=ctx, page=page, surah=s))
    b.adjust(2)
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text=t("btn.prev"), callback_data=SurahPick(ctx=ctx, page=page - 1).pack()))
    if page < pages - 1:
        nav.append(InlineKeyboardButton(text=t("btn.next"), callback_data=SurahPick(ctx=ctx, page=page + 1).pack()))
    if nav:
        b.row(*nav)
    return b.as_markup()


def surah_pages_total() -> int:
    return -(-114 // SURAHS_PER_PAGE)


def direction(ctx: str = "onb") -> InlineKeyboardMarkup:
    cls = (lambda v: Onb(step="dir", value=v)) if ctx == "onb" else (lambda v: Setting(field="dir", value=v))
    return kb([[(t("onb.dir_backward"), cls("backward").pack())], [(t("onb.dir_forward"), cls("forward").pack())]])


def daily(ctx: str = "onb") -> InlineKeyboardMarkup:
    def cd(v: str) -> str:
        return (Onb(step="daily", value=v) if ctx == "onb" else Setting(field="daily", value=v)).pack()

    return kb([[(n, cd(n)) for n in ("1", "3", "5", "10")], [(t("onb.daily_custom"), cd("custom"))]])


def reciters(ctx: str = "onb", current: str | None = None) -> InlineKeyboardMarkup:
    rows = []
    for i, key in enumerate(RECITER_KEYS):
        mark = "✅ " if key == current else ""
        cd = (Onb(step="reciter", value=str(i)) if ctx == "onb" else Setting(field="reciter", value=str(i))).pack()
        rows.append([(mark + RECITERS[key], cd), ("🔊", Sample(idx=i).pack())])
    return kb(rows)


def times(ctx: str = "onb") -> InlineKeyboardMarkup:
    def cd(v: str) -> str:
        return (
            Onb(step="time", value=v.replace(":", ""))
            if ctx == "onb"
            else Setting(field="time", value=v.replace(":", ""))
        ).pack()

    b = [
        [(x, cd(x)) for x in TIME_PRESETS[:4]],
        [(x, cd(x)) for x in TIME_PRESETS[4:]],
        [(t("onb.time_custom"), cd("custom"))],
    ]
    return kb(b)


def timezones(ctx: str = "onb") -> InlineKeyboardMarkup:
    def cd(v: str) -> str:
        return (Onb(step="tz", value=v) if ctx == "onb" else Setting(field="tz", value=v)).pack()

    rows = [[(z, cd(z)) for z in COMMON_TZ[i : i + 2]] for i in range(0, len(COMMON_TZ), 2)]
    rows.append([(t("onb.tz_custom"), cd("custom"))])
    return kb(rows)


def translations(ctx: str = "onb") -> InlineKeyboardMarkup:
    def cd(v: str) -> str:
        return (Onb(step="tr", value=v) if ctx == "onb" else Setting(field="tr", value=v)).pack()

    return kb([[(t("tr.latn"), cd("latn"))], [(t("tr.cyrl"), cd("cyrl"))], [(t("tr.none"), cd("none"))]])


def yes_no(ctx: str, field: str) -> InlineKeyboardMarkup:
    def cd(v: str) -> str:
        return (Onb(step=field, value=v) if ctx == "onb" else Setting(field=field, value=v)).pack()

    return kb([[(t("yes"), cd("1")), (t("no"), cd("0"))]])


def onb_finish() -> InlineKeyboardMarkup:
    return kb([[(t("onb.start_now"), Lesson(action="start").pack())], [(t("onb.later"), Onb(step="later").pack())]])


# ── Dars ──


def more_new() -> InlineKeyboardMarkup:
    return kb([[(t("today.more"), Lesson(action="more").pack())]])


def today_start() -> InlineKeyboardMarkup:
    return kb([[(t("today.start"), Lesson(action="start").pack())]])


def new_card(ayah_id: int, repeat: int) -> InlineKeyboardMarkup:
    return kb(
        [
            [
                (t("card.btn_repeat", n=repeat), Lesson(action="repeat", ayah=ayah_id).pack()),
                (t("recite.btn"), Recite(action="start", ayah=ayah_id, mode="l").pack()),
            ],
            [
                (t("card.btn_learned"), Lesson(action="learned", ayah=ayah_id).pack()),
                (t("card.btn_next"), Lesson(action="next", ayah=ayah_id).pack()),
            ],
        ]
    )


def review_hidden(ayah_id: int) -> InlineKeyboardMarkup:
    return kb(
        [
            [(t("review.btn_recite"), Recite(action="start", ayah=ayah_id, mode="r").pack())],
            [(t("review.btn_show"), Review(action="show", ayah=ayah_id).pack())],
        ]
    )


def review_grade(ayah_id: int) -> InlineKeyboardMarkup:
    return kb(
        [
            [
                (t("review.btn_good"), Review(action="good", ayah=ayah_id).pack()),
                (t("review.btn_hard"), Review(action="hard", ayah=ayah_id).pack()),
                (t("review.btn_fail"), Review(action="fail", ayah=ayah_id).pack()),
            ],
            [(t("card.btn_audio"), Review(action="audio", ayah=ayah_id).pack())],
        ]
    )


# ── Sozlamalar ──


def settings_menu() -> InlineKeyboardMarkup:
    fields = [
        "daily",
        "reciter",
        "time",
        "tz",
        "translation",
        "translit",
        "arabic",
        "repeat",
        "limit",
        "direction",
        "reset",
    ]
    rows = []
    for i in range(0, len(fields), 2):
        rows.append([(t(f"settings.{f}"), Setting(field="open", value=f).pack()) for f in fields[i : i + 2]])
    return kb(rows)


def numbers(field: str, options: list[int]) -> InlineKeyboardMarkup:
    return kb(
        [
            [(str(n), Setting(field=field, value=str(n)).pack()) for n in options],
            [(t("onb.daily_custom"), Setting(field=field, value="custom").pack())],
        ]
    )


def confirm(what: str, yes_text: str) -> InlineKeyboardMarkup:
    return kb(
        [[(yes_text, Confirm(what=what, yes=True).pack()), (t("btn.cancel"), Confirm(what=what, yes=False).pack())]]
    )


# ── Ovozli tekshiruv ──


def recite_result(
    ayah_id: int, mode: str, to: int, rules: list[str], rule_names: dict[str, str], share: bool = False
) -> InlineKeyboardMarkup:
    rows = [
        [
            (t("recite.btn_again"), Recite(action="again", ayah=ayah_id, mode=mode, to=to).pack()),
            (t("recite.btn_listen"), Recite(action="listen", ayah=ayah_id, mode=mode, to=to).pack()),
        ]
    ]
    if mode == "l":
        rows.append(
            [
                (t("card.btn_learned"), Lesson(action="learned", ayah=ayah_id).pack()),
                (t("card.btn_next"), Lesson(action="next", ayah=ayah_id).pack()),
            ]
        )
    elif mode in ("r", "k"):
        rows.append([(t("recite.btn_next"), Recite(action="next", ayah=ayah_id, mode=mode, to=to).pack())])
    if share:
        rows.append([(t("share.btn"), Share(ayah=ayah_id, score=0).pack())])
    info = [(t("recite.info_btn", name=rule_names.get(r, r)), Info(rule=r).pack()) for r in rules]
    rows.extend(info[i : i + 2] for i in range(0, len(info), 2))
    return kb(rows)


def link_recite(first: int, last: int) -> InlineKeyboardMarkup:
    return kb([[(t("link.btn_recite"), Recite(action="start", ayah=first, mode="k", to=last).pack())]])


def free_card(ayah_id: int, has_prev: bool, has_next: bool, surah: int | None = None) -> InlineKeyboardMarkup:
    rows = [
        [
            (t("free.btn_listen"), Free(action="listen", ayah=ayah_id).pack()),
            (t("recite.btn"), Recite(action="start", ayah=ayah_id, mode="f").pack()),
        ]
    ]
    nav = []
    if has_prev:
        nav.append((t("free.btn_prev"), Free(action="show", ayah=ayah_id - 1).pack()))
    if has_next:
        nav.append((t("free.btn_next"), Free(action="show", ayah=ayah_id + 1).pack()))
    if nav:
        rows.append(nav)
    if surah:
        rows.append([(t("surah.btn"), Free(action="surah", ayah=surah).pack())])
    return kb(rows)


def surah_listen(surah: int) -> InlineKeyboardMarkup:
    return kb([[(t("surah.btn"), Free(action="surah", ayah=surah).pack())]])


# ── 3-bosqich ──


class Practice(CallbackData, prefix="pr"):
    rule: str


class Grp(CallbackData, prefix="gr"):
    action: str  # open | task | link | delete | leave
    gid: int


class Share(CallbackData, prefix="sh"):
    ayah: int
    score: int


class TaskOpen(CallbackData, prefix="tk"):
    tid: int


def practice_buttons(rules: list[tuple[str, str]]) -> InlineKeyboardMarkup | None:
    if not rules:
        return None
    return kb([[(t("practice.btn", name=name), Practice(rule=rule).pack())] for rule, name in rules])


def groups_list(items: list[tuple[int, str, str]]) -> InlineKeyboardMarkup | None:
    """items: (gid, name, role)."""
    rows = []
    for gid, name, role in items:
        if role == "teacher":
            rows.append([(t("group.btn_open", name=name), Grp(action="open", gid=gid).pack())])
        else:
            rows.append([(t("group.btn_leave", name=name), Grp(action="leave", gid=gid).pack())])
    return kb(rows) if rows else None


def group_dashboard(gid: int) -> InlineKeyboardMarkup:
    return kb(
        [
            [
                (t("group.btn_task"), Grp(action="task", gid=gid).pack()),
                (t("group.btn_link"), Grp(action="link", gid=gid).pack()),
            ],
            [(t("group.btn_delete"), Grp(action="delete", gid=gid).pack())],
        ]
    )


def task_card(first: int, last: int) -> InlineKeyboardMarkup:
    return kb(
        [
            [
                (t("task.btn_listen"), Recite(action="listen", ayah=first, mode="f", to=last).pack()),
                (t("task.btn_recite"), Recite(action="start", ayah=first, mode="f", to=last).pack()),
            ]
        ]
    )


def tasks_list(items: list[tuple[int, str]]) -> InlineKeyboardMarkup | None:
    return (
        kb([[(t("task.btn_open", range=label), TaskOpen(tid=tid).pack())] for tid, label in items]) if items else None
    )
