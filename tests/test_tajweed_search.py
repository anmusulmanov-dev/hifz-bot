from tajweed_service.search import Searcher, simplify


def test_simplify_drops_marks_and_repeats():
    assert simplify("ءَللَااهُ لَاااا") == "ءَلَاهُلَا"
    assert simplify("مِںںںشَررِ") == "مِنشَرِ"


def test_search_finds_start_ayah_and_spans():
    items = [
        (1, 1, simplify("قُل هُوَ للَااهُ ءَحَدڇ")),
        (2, 1, simplify("ءَللَااهُ صصَمَد")),
        (3, 1, simplify("لَم يَلِد وَلَم يُۥۥلَد")),
        (4, 2, simplify("قُل ءَعُۥۥذُ بِرَببِ لفَلَق")),
    ]
    s = Searcher(items)
    assert s.search("قُل هُوَ للَااهُ ءَحَد")[0].ayah_id == 1
    # 2-oyat oxiridan 3-oyat boshigacha — boshlanish 2-oyatda
    assert s.search("صصَمَد لَم يَلِد وَلَم")[0].ayah_id == 2
    assert s.search("قُل ءَعُۥۥذُ بِرَببِ")[0].ayah_id == 4
    assert s.search("قُ") == []
