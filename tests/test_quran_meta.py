import pytest

from tajweed_service.quran_meta import AYAH_COUNTS, TOTAL_AYAHS, ayah_id, ayah_key


def test_totals():
    assert len(AYAH_COUNTS) == 114
    assert sum(AYAH_COUNTS) == TOTAL_AYAHS == 6236


@pytest.mark.parametrize(
    "aid,key",
    [(1, (1, 1)), (7, (1, 7)), (8, (2, 1)), (262, (2, 255)), (6230, (113, 5)), (6231, (114, 1)), (6236, (114, 6))],
)
def test_roundtrip(aid, key):
    assert ayah_key(aid) == key
    assert ayah_id(*key) == aid


def test_all_roundtrip():
    for aid in range(1, TOTAL_AYAHS + 1):
        assert ayah_id(*ayah_key(aid)) == aid


@pytest.mark.parametrize("bad", [0, 6237, -1])
def test_out_of_range(bad):
    with pytest.raises(ValueError):
        ayah_key(bad)


def test_bad_key():
    with pytest.raises(ValueError):
        ayah_id(1, 8)
