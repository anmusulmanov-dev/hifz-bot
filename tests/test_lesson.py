import pytest

from bot.services.lesson import DayPlan, QuranIndex, day_plan, hint_words, new_ayah_sequence, next_new_ayahs

# Kichik soxta Qur'on: 3 sura, 2 pora
#  id: 1 2 3 | 4 5 | 6 7 8
#  sura 1     | 2   | 3
#  pora 1 1 1 | 1 2 | 2 2 2   (2-sura o'rtasida pora almashadi)
IDX = QuranIndex(surah=[1, 1, 1, 2, 2, 3, 3, 3], juz=[1, 1, 1, 1, 2, 2, 2, 2])


def test_forward_order():
    assert IDX.order("forward") == [1, 2, 3, 4, 5, 6, 7, 8]


def test_backward_order_by_juz_desc_ayahs_asc():
    assert IDX.order("backward") == [5, 6, 7, 8, 1, 2, 3, 4]


def test_sequence_starts_at_surah_and_wraps():
    assert new_ayah_sequence(IDX, "forward", 2) == [4, 5, 6, 7, 8, 1, 2, 3]
    assert new_ayah_sequence(IDX, "backward", 3) == [6, 7, 8, 1, 2, 3, 4, 5]


def test_unknown_direction_and_surah():
    with pytest.raises(ValueError):
        IDX.order("sideways")
    with pytest.raises(ValueError):
        IDX.first_of_surah(9)


def test_next_new_skips_learned_and_skipped():
    seq = new_ayah_sequence(IDX, "forward", 1)
    assert next_new_ayahs(seq, {1, 2}, 3) == [3, 4, 5]
    assert next_new_ayahs(seq, {1, 2}, 2, skip={3}) == [4, 5]
    assert next_new_ayahs(seq, set(range(1, 9)), 3) == []
    assert next_new_ayahs(seq, set(), 0) == []


def test_day_plan_does_not_accumulate():
    # kecha bajarilmagan hajm bugunga qo'shilmaydi: har kuni faqat daily_new
    assert day_plan(3, 0, 12, 50, 0) == DayPlan(new=3, reviews=12)
    assert day_plan(3, 2, 12, 50, 10) == DayPlan(new=1, reviews=12)
    assert day_plan(3, 5, 0, 50, 0) == DayPlan(new=0, reviews=0)


def test_day_plan_review_limit():
    assert day_plan(3, 0, 80, 50, 0).reviews == 50
    assert day_plan(3, 0, 80, 50, 45).reviews == 5
    assert day_plan(3, 0, 80, 50, 60).reviews == 0
    assert day_plan(0, 0, 0, 50, 0).empty


def test_hint_words():
    assert hint_words(["a", "b", "c", "d", "e", "f"]) == "a b c"
    assert hint_words(["a", "b", "c", "d"]) == "a b"
    assert hint_words(["a", "b"]) == "a"
    assert hint_words(["a"]) == "a"


def test_explicit_sparse_ids():
    idx = QuranIndex(surah=[1, 78, 78], juz=[1, 30, 30], ids=[1, 5673, 5674])
    assert idx.first_of_surah(78) == 5673
    assert idx.order("backward") == [5673, 5674, 1]
    assert new_ayah_sequence(idx, "forward", 78) == [5673, 5674, 1]
