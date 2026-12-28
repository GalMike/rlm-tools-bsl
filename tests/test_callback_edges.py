"""Обработчики, назначенные по имени, в графе вызовов (issue #117): ``call_kind='callback'``."""

import sqlite3

import pytest

from rlm_tools_bsl.bsl_helpers import make_bsl_helpers
from rlm_tools_bsl.bsl_index import IndexBuilder, IndexReader, _extract_calls_from_body
from rlm_tools_bsl.format_detector import detect_format
from rlm_tools_bsl.helpers import make_helpers

_TARGET = "CommonModules/Цель/Ext/Module.bsl"
_CALLS = "CommonModules/Вызовы/Ext/Module.bsl"
_FORM = "CommonForms/Окно/Ext/Form/Module.bsl"

_TARGET_BSL = """\
Процедура ПослеВыбора(Ответ, Параметры) Экспорт
КонецПроцедуры

Процедура ПриОшибке(Ошибка, Стандартная, Параметры) Экспорт
КонецПроцедуры
"""

_CALLS_BSL = """\
Процедура Спросить() Экспорт
	А = Новый ОписаниеОповещения("ПослеВыбора", Цель, , "ПриОшибке", Цель);
	Б = Новый ОписаниеОповещения("Свой", ЭтотОбъект);
	ПодключитьОбработчикОжидания("Тик", 1);
	// В = Новый ОписаниеОповещения("ПослеВыбора", Цель);
	Г = "Новый ОписаниеОповещения(""ПослеВыбора"", Цель)";
КонецПроцедуры

Процедура Напрямую() Экспорт
	Цель.ПослеВыбора(1, 2);
КонецПроцедуры

Процедура Свой(Ответ, Параметры) Экспорт
КонецПроцедуры

Процедура Тик()
КонецПроцедуры
"""

_FORM_BSL = """\
Процедура Команда(Команда)
	Обработчик = Новый ОписаниеОповещения("Свой", Параметры.Форма);
КонецПроцедуры

Процедура Тик()
КонецПроцедуры
"""


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8-sig")


def _helpers(cf, reader, extensions=()):
    base, resolve_safe = make_helpers(str(cf), idx_reader=reader)
    return make_bsl_helpers(
        str(cf),
        resolve_safe,
        base["read_file"],
        base["grep"],
        base["glob_files"],
        format_info=detect_format(str(cf)),
        idx_reader=reader,
        extension_paths=[str(p) for p in extensions],
        current_config_role="main",
        current_config_root=str(cf),
    )


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    monkeypatch.setenv("RLM_INDEX_DIR", str(tmp_path / "idx"))
    cf = tmp_path / "cf"
    _write(cf, "Configuration.xml", "<MetaDataObject><Configuration/></MetaDataObject>")
    _write(cf, _TARGET, _TARGET_BSL)
    _write(cf, _CALLS, _CALLS_BSL)
    _write(cf, _FORM, _FORM_BSL)
    return cf


def _callbacks(text):
    lines = ["Процедура П()", *text.splitlines(), "КонецПроцедуры"]
    return [(c, ln, via) for c, ln, via, kind in _extract_calls_from_body(lines, 1, len(lines)) if kind == "callback"]


@pytest.mark.parametrize(
    "code, expected",
    [
        ('О = Новый ОписаниеОповещения("М", ЭтотОбъект);', ["М"]),
        ('О = Новый ОписаниеОповещения("М", ЭтаФорма, Параметры);', ["М"]),
        ('О = New NotifyDescription("М", ThisObject);', ["М"]),
        ('О = новый описаниеоповещения ( "М" , Модуль );', ["Модуль.М"]),
        ('О = Новый ОписаниеОповещения("М", Параметры.Форма);', [".М"]),
        ('О = Новый ОписаниеОповещения("М", ОбщийМодуль("Х"));', [".М"]),
        ('О = Новый ОписаниеОповещения("М", А, Новый Структура("К, Л", 1, 2), "Е", Б);', ["А.М", "Б.Е"]),
        ('О = Новый ОписаниеОповещения(,,, "Е", ЭтотОбъект);', ["Е"]),
        ('ПодключитьОбработчикОжидания("М", 0.1, Истина);', ["М"]),
        ('AttachIdleHandler("М", 1);', ["М"]),
        ('Форма.ПодключитьОбработчикОжидания("М", 1);', ["Форма.М"]),
        ('ЭтотОбъект.ПодключитьОбработчикОжидания("М", 1);', ["М"]),
        ('Контекст.Форма.ПодключитьОбработчикОжидания("М", 1);', [".М"]),
        # ребра нет: имя вычисляется, модуль не задан, это не назначение либо не код
        ("О = Новый ОписаниеОповещения(ИмяМетода, ЭтотОбъект);", []),
        ('О = Новый ОписаниеОповещения("М" + Суффикс, ЭтотОбъект);', []),
        ('О = Новый ОписаниеОповещения("М");', []),
        ("О = Новый ОписаниеОповещения;", []),
        ('ОтключитьОбработчикОжидания("М");', []),
        ('// Новый ОписаниеОповещения("М", ЭтотОбъект)', []),
        ('О = Новый ОписаниеОповещения("М", ЭтотОбъект', []),
    ],
)
def test_extracted_target(code, expected):
    assert _callbacks(code) == [(name, 2, None) for name in expected]


def test_arguments_on_several_lines():
    code = 'А = 1;\nО = Новый ОписаниеОповещения(\n\t"М", // имя, модуль\n\tЭтотОбъект);\nПодключитьОбработчикОжидания\n("Н", 1);'
    assert _callbacks(code) == [("М", 3, None), ("Н", 6, None)]


_EXPECTED = {
    ("ПослеВыбора", _TARGET): [("Спросить", 2, "callback"), ("Напрямую", 10, "call")],
    ("ПриОшибке", _TARGET): [("Спросить", 2, "callback")],
    ("Тик", _CALLS): [("Спросить", 4, "callback")],
    ("Тик", _FORM): [],
}


@pytest.mark.parametrize("with_index", [True, False])
def test_callers(tree, with_index):
    reader = IndexReader(IndexBuilder().build(str(tree))) if with_index else None
    try:
        bsl = _helpers(tree, reader)
        for (name, hint), expected in _EXPECTED.items():
            got = bsl["find_callers_context"](name, module_hint=hint)["callers"]
            assert [(c["caller_name"], c["line"], c["call_kind"]) for c in got] == expected, name
    finally:
        if reader:
            reader.close()


def test_edge_precision_and_path(tree):
    reader = IndexReader(IndexBuilder().build(str(tree)))
    try:
        rows = reader.get_callers("Свой", _CALLS)["callers"]
        # Модуль, заданный выражением, — кандидат по имени, а не точное ребро.
        assert [(r["caller_name"], r["call_kind"], r["edge_exact"]) for r in rows] == [
            ("Команда", "callback", False),
            ("Спросить", "callback", True),
        ]
        bsl = _helpers(tree, reader)
        path = bsl["find_path"]("Спросить", "ПриОшибке")
        assert path["found"] is True and path["path"][0]["call_kind"] == "callback"
        # Назначение — не прямой вызов: в счётчики и поток аудита адресатов оно не входит.
        assert reader.get_call_counts() == {"module_resolved": 1, "manager_calls": 0, "launches": 0, "dynamic": 0}
        assert reader.get_launch_calls() == []
        assert bsl["find_unresolved_calls"]()["issues"] == []
    finally:
        reader.close()


def _edges(db):
    con = sqlite3.connect(db)
    try:
        return sorted(
            con.execute(
                "SELECT mod.rel_path, m.name, c.callee_name, c.line, COALESCE(c.callee_key, '') FROM calls c "
                "JOIN methods m ON m.id = c.caller_id JOIN modules mod ON mod.id = m.module_id "
                "WHERE c.call_kind = 'callback'"
            ).fetchall()
        )
    finally:
        con.close()


def test_update_equals_build_when_only_the_target_changed(tree, monkeypatch):
    """Обработчик стал неэкспортным: ключ ребра в НЕизменённом модуле пересчитан, как при новой сборке."""
    db = IndexBuilder().build(str(tree))
    before = _edges(db)
    assert (_CALLS, "Спросить", "Цель.ПриОшибке", 2, f"{_TARGET}::приошибке") in before
    _write(tree, _TARGET, _TARGET_BSL.replace("Стандартная, Параметры) Экспорт", "Стандартная, Параметры)"))
    IndexBuilder().update(str(tree))
    updated = _edges(db)
    assert (_CALLS, "Спросить", "Цель.ПриОшибке", 2, "") in updated
    monkeypatch.setenv("RLM_INDEX_DIR", str(tree.parent / "idx2"))
    assert _edges(IndexBuilder().build(str(tree))) == updated


def test_callers_from_extension(tmp_path, monkeypatch):
    """Обработчик общего модуля основной конфигурации, назначенный в коде расширения."""
    from test_call_graph_edges import _CF_EXT_XML, _CF_MAIN_XML

    monkeypatch.setenv("RLM_INDEX_DIR", str(tmp_path / "idx"))
    cf, cfe = tmp_path / "src" / "cf", tmp_path / "src" / "cfe" / "Расш"
    _write(cf, "Configuration.xml", _CF_MAIN_XML)
    _write(cf, _TARGET, _TARGET_BSL)
    _write(cfe, "Configuration.xml", _CF_EXT_XML)
    _write(
        cfe,
        "CommonModules/рсш_Код/Ext/Module.bsl",
        'Процедура рсш_Старт() Экспорт\n\tО = Новый ОписаниеОповещения("ПослеВыбора", Цель);\nКонецПроцедуры\n',
    )
    reader = IndexReader(IndexBuilder().build(str(cf)))
    try:
        got = _helpers(cf, reader, [cfe])["find_callers_context"]("ПослеВыбора", module_hint=_TARGET)
        assert [(c["caller_name"], c["line"], c["call_kind"]) for c in got["callers"]] == [("рсш_Старт", 2, "callback")]
    finally:
        reader.close()
