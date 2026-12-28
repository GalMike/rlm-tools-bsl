"""Вызовы из тела модуля — кода после последней процедуры (issue #121): ``_meta.module_body_callers``."""

import sqlite3

import pytest
from test_callback_edges import _helpers, _write

from rlm_tools_bsl.bsl_index import (
    IndexBuilder,
    IndexReader,
    _extract_module_body_calls,
    _parse_procedures_from_lines,
)

_PRICES = "CommonModules/Цены/Ext/Module.bsl"
_SALES = "CommonModules/Продажи/Ext/Module.bsl"
_LOAD = "DataProcessors/Загрузка/Ext/ObjectModule.bsl"
_OTHER = "DataProcessors/Другая/Ext/ObjectModule.bsl"

_LOAD_BSL = """\
Перем Кэш;

Процедура Инициализировать()
	Кэш = 1;
КонецПроцедуры

#Область Инициализация
Инициализировать(); // Цены.Курс()
Кэш = Цены.Курс();
Текст = "Цены.Курс()";
#КонецОбласти
"""


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    monkeypatch.setenv("RLM_INDEX_DIR", str(tmp_path / "idx"))
    cf = tmp_path / "cf"
    _write(cf, "Configuration.xml", "<MetaDataObject><Configuration/></MetaDataObject>")
    _write(cf, _PRICES, "Функция Курс() Экспорт\n\tВозврат 1;\nКонецФункции\n")
    _write(cf, _SALES, "Процедура Расчет() Экспорт\n\tА = Цены.Курс();\nКонецПроцедуры\n")
    _write(cf, _LOAD, _LOAD_BSL)
    _write(cf, _OTHER, "Процедура Инициализировать()\nКонецПроцедуры\n\nИнициализировать();\nЗначение.Курс();\n")
    return cf


def _body_calls(text):
    lines = text.splitlines()
    return _extract_module_body_calls(lines, _parse_procedures_from_lines(lines))


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Процедура П()\n\tА();\nКонецПроцедуры\n\nБ();", [("Б", 5, None, None)]),
        ("А();\nСправочники.Х.М();", [("А", 1, None, None), ("Х.М", 2, "Catalogs", None)]),
        (
            'Процедура П()\nКонецПроцедуры\nО = Новый ОписаниеОповещения("П", ЭтотОбъект);',
            [("П", 3, None, "callback")],
        ),
        ("Процедура П()\nКонецПроцедуры\n// Б();\nТ = 1;", []),
        ("Процедура П()\n\tБ();\nКонецПроцедуры", []),
        ("Процедура П()\n\tБ();", []),
        # объявление не разобрано (нет скобок): его код телом модуля не считается
        ("Процедура П()\nКонецПроцедуры\nПроцедура Битая\n\tБ();\nКонецПроцедуры", []),
    ],
)
def test_extracted_calls(text, expected):
    assert _body_calls(text) == expected


def _places(bsl, name, hint=""):
    meta = bsl["find_callers_context"](name, module_hint=hint)["_meta"]
    return [(r["file"], r["line"]) for r in meta.get("module_body_callers", [])]


def test_places_on_index(tree):
    reader = IndexReader(IndexBuilder().build(str(tree)))
    try:
        bsl = _helpers(tree, reader)
        assert _places(bsl, "Инициализировать", _LOAD) == [(_LOAD, 8)]
        assert _places(bsl, "Инициализировать") == [(_OTHER, 4), (_LOAD, 8)]
        # Цель известна точно: `Значение.Курс()` — метод другого значения
        assert _places(bsl, "Курс", _PRICES) == [(_LOAD, 9)]
        assert _places(bsl, "Расчет", _SALES) == []

        zero = bsl["find_callers_context"]("Инициализировать", module_hint=_LOAD)
        assert zero["callers"] == [] and "module_body_callers" in zero["_meta"]["hint"]
        full = bsl["find_callers_context"]("Курс", module_hint=_PRICES)
        assert [c["caller_name"] for c in full["callers"]] == ["Расчет"] and full["_meta"]["total_callers"] == 1
        assert "module_body_callers" not in bsl["find_callers_context"]("Расчет", module_hint=_SALES)["_meta"]

        node = bsl["find_call_hierarchy"]("Инициализировать", depth=1, module_hint=_LOAD)["tree"][0]
        assert [(r["file"], r["line"]) for r in node["module_body_callers"]] == [(_LOAD, 8)]
    finally:
        reader.close()


def test_places_without_index(tree):
    bsl = _helpers(tree, None)
    assert _places(bsl, "Инициализировать", _LOAD) == [(_LOAD, 8)]
    # Без индекса цель точно не разрешается: отбор по имени, как и у строк callers
    assert sorted(_places(bsl, "Курс", _PRICES)) == [(_OTHER, 5), (_LOAD, 9)]


def _rows(db):
    con = sqlite3.connect(db)
    try:
        return sorted(
            con.execute(
                "SELECT m.rel_path, b.callee_name, b.line FROM module_body_calls b "
                "LEFT JOIN modules m ON m.id = b.module_id"
            ).fetchall()
        )
    finally:
        con.close()


def test_update_equals_build(tree, monkeypatch):
    db = IndexBuilder().build(str(tree))
    assert (_LOAD, "Цены.Курс", 9) in _rows(db)
    _write(tree, _LOAD, _LOAD_BSL.replace("Кэш = Цены.Курс();", "Кэш = 2;"))
    (tree / _OTHER).unlink()
    IndexBuilder().update(str(tree))
    updated = _rows(db)
    assert updated == [(_LOAD, "Инициализировать", 8)]
    monkeypatch.setenv("RLM_INDEX_DIR", str(tree.parent / "idx2"))
    assert _rows(IndexBuilder().build(str(tree))) == updated


def test_no_calls_index_has_no_rows_and_old_index_answers(tree):
    db = IndexBuilder().build(str(tree), build_calls=False)
    assert _rows(db) == []
    con = sqlite3.connect(db)
    con.execute("DROP TABLE module_body_calls")  # индекс до v20
    con.commit()
    con.close()
    reader = IndexReader(db)
    try:
        assert reader.get_module_body_callers("Курс") == []
    finally:
        reader.close()


def test_update_rebuilds_the_previous_generation(tree):
    """Индекс v19: модули не менялись, но первый же ``update`` обязан пересобрать его и принести новые строки."""
    db = IndexBuilder().build(str(tree))
    expected = _rows(db)
    con = sqlite3.connect(db)
    con.execute("DROP TABLE module_body_calls")
    con.execute("UPDATE index_meta SET value = '19' WHERE key IN ('version', 'builder_version')")
    con.commit()
    con.close()
    assert IndexBuilder().update(str(tree))["rebuild_reason"] == "schema upgrade v19->20"
    assert _rows(db) == expected
