"""Suralarning o'zbekcha (lotin) nomlari, Mus'haf tartibida. Indeks = sura raqami - 1."""

SURAH_NAMES_UZ: tuple[str, ...] = (
    "Fotiha", "Baqara", "Oli Imron", "Niso", "Moida", "Anʼom", "Aʼrof", "Anfol", "Tavba", "Yunus",
    "Hud", "Yusuf", "Raʼd", "Ibrohim", "Hijr", "Nahl", "Isro", "Kahf", "Maryam", "Toha",
    "Anbiyo", "Haj", "Moʻminun", "Nur", "Furqon", "Shuaro", "Naml", "Qasas", "Ankabut", "Rum",
    "Luqmon", "Sajda", "Ahzob", "Saba", "Fotir", "Yosin", "Soffot", "Sod", "Zumar", "Gʻofir",
    "Fussilat", "Shuro", "Zuxruf", "Duxon", "Josiya", "Ahqof", "Muhammad", "Fath", "Hujurot", "Qof",
    "Zoriyot", "Tur", "Najm", "Qamar", "Rahmon", "Voqiʼa", "Hadid", "Mujodala", "Hashr", "Mumtahana",
    "Sof", "Jumʼa", "Munofiqun", "Tagʻobun", "Taloq", "Tahrim", "Mulk", "Qalam", "Hoqqa", "Maʼorij",
    "Nuh", "Jin", "Muzzammil", "Muddassir", "Qiyomat", "Inson", "Mursalot", "Nabaʼ", "Noziʼot", "Abasa",
    "Takvir", "Infitor", "Mutoffifin", "Inshiqoq", "Buruj", "Toriq", "Aʼlo", "Gʻoshiya", "Fajr", "Balad",
    "Shams", "Layl", "Zuho", "Sharh", "Tin", "Alaq", "Qadr", "Bayyina", "Zalzala", "Odiyot",
    "Qoriʼa", "Takosur", "Asr", "Humaza", "Fil", "Quraysh", "Moʻun", "Kavsar", "Kofirun", "Nasr",
    "Masad", "Ixlos", "Falaq", "Nos",
)  # fmt: skip


def surah_name_uz(surah: int) -> str:
    return SURAH_NAMES_UZ[surah - 1]
