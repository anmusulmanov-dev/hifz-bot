import pytest

from bot.config import RECITERS
from bot.services import surah_audio as sa
from bot.services.audio import AudioUnavailable


def test_every_reciter_has_full_surah_source():
    assert set(sa.MP3QURAN) == set(RECITERS)
    assert sa.url("Husary_128kbps", 2) == "https://cdn.mp3quran.net/audio/mahmoud-husary/r1/002.mp3"
    assert sa.url("Alafasy_128kbps", 114).endswith("/mishary-alafasy/r1/114.mp3")


def test_unknown_reciter():
    with pytest.raises(AudioUnavailable):
        sa.url("Nobody_64kbps", 1)


def test_target_kbps_fits_upload_limit():
    baqara_husary = 2.6 * 3600  # ~2 soat 36 daqiqa
    kbps = sa.target_kbps(baqara_husary)
    assert sa.MIN_KBPS <= kbps <= sa.MAX_KBPS
    assert kbps * 1000 / 8 * baqara_husary <= sa.UPLOAD_LIMIT
    assert sa.target_kbps(600) == sa.MAX_KBPS  # qisqa sura — yuqori sifat
    assert sa.target_kbps(10 * 3600) == sa.MIN_KBPS
    assert sa.target_kbps(0) == sa.MAX_KBPS


def test_reciter_folders_look_valid():
    # everyayah papka nomlari: bo'sh joysiz; ko'rsatiladigan nom bo'sh emas va takrorlanmaydi
    assert len(RECITERS) >= 20
    assert all(" " not in k and v.strip() for k, v in RECITERS.items())
    assert len(set(RECITERS.values())) == len(RECITERS)
    assert all(u.startswith("https://") and u.endswith("/") for u in sa.MP3QURAN.values())
