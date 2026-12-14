#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка вкладки «📅 График проектирования» (П9).

Что проверяется
---------------
A. Таблица вкладки: ровно 5 колонок в порядке ТЗ владельца —
   «Шифр РД», «Дисциплина», «Раздел», «Здание»,
   «Наименование основного комплекта».
B. «Здание»: считается из 4-го блока шифра по общему справочнику
   BLOCK_OPTIONS (`vitro/ui/_filters.py::block_label_from_code`):
     АТ-РД-АОВ-С-00 → Стилобат
     АТ-РД-КЖ1-1-00 → Корпус 1
     АТ-РД-АПТ-1-00 → Корпус 1
     мусорный / пустой блок → "" (не «None» и не «nan», без исключения)
   Своей копии словаря во вкладке нет.
C. Пустые значения — пустые строки, а не «nan»/«None».
D. Фильтры вкладки (дисциплина / раздел / здание / поиск) возвращают
   ожидаемые строки; пустой ввод ничего не отсекает и не падает.
E. Выгрузка: `export_filename("График проектирования")` начинается
   с кода проекта из .env (20139_), XLSX собирается с теми же
   5 колонками; пустой срез не падает.
F. AppTest: старт приложения → 11 вкладок, новая — вторая;
   переключение на «График проектирования» при пустом plan_kits →
   0 исключений и видно сообщение «Ведомость не загружена»;
   на копии БД с 3 синтетическими строками plan_kits → таблица есть,
   колонки в нужном порядке, кнопка выгрузки есть.

База: копии боевой `data/vitro.db` делаются в `data/_tmp/` штатным
SQLite-механизмом VACUUM INTO (боевая открывается только на чтение и
не изменяется). Синтетические строки пишутся только в копию.

Запуск:
    .venv\\Scripts\\python.exe scripts\\check_schedule_tab.py
Итог: 0 — все проверки прошли, 1 — есть провал.
"""

from __future__ import annotations

import io
import os
import sqlite3
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Streamlit/AppTest и открытые XLSX пишут во временный каталог: TEMP системы
# в песочнице бывает недоступен — уводим внутрь проекта (как в
# check_zebra_editors.py).
_TMP = ROOT / "data" / "_tmp"
_TMP.mkdir(parents=True, exist_ok=True)
for _var in ("TMP", "TEMP", "TMPDIR"):
    os.environ[_var] = str(_TMP)

import pandas as pd  # noqa: E402

# Копии БД: «пустая» (plan_kits пуст, как в боевой) и «с синтетикой».
# SQLITE_PATH выставляем ДО импорта vitro.sqlite_db: приложение под AppTest
# стартует на копии, а не на боевой базе (init_db пишет схему — боевую
# `data/vitro.db` проверка не должна трогать вообще).
_UID = uuid.uuid4().hex[:8]
DB_EMPTY = _TMP / f"schedule_check_empty_{_UID}.db"
DB_KITS = _TMP / f"schedule_check_kits_{_UID}.db"
os.environ["SQLITE_PATH"] = str(DB_EMPTY)

from vitro import config  # noqa: E402
from vitro.ui import design_schedule as ds  # noqa: E402
from vitro.ui._filters import BLOCK_OPTIONS, block_label_from_code  # noqa: E402
from vitro.ui._utils import export_filename  # noqa: E402

# Порядок колонок по ТЗ — записан буквально (проверка не подстраивается
# под код: поменяют порядок в модуле — тест упадёт).
ORDER_ETALON = [
    "Шифр РД", "Дисциплина", "Раздел", "Здание",
    "Наименование основного комплекта",
]

FAILS: list[str] = []
PASSED = 0


def check(name: str, ok: bool, detail: str = "") -> bool:
    """Мини-фреймворк проекта: OK/FAIL + итог через sys.exit."""
    global PASSED
    if ok:
        PASSED += 1
        print(f"  OK   {name}")
    else:
        FAILS.append(name + (f" — {detail}" if detail else ""))
        print("  FAIL " + name + (f" — {detail}" if detail else ""))
    return ok


# ---------------------------------------------------------------------------
#  Синтетический срез plan_kits (те же колонки, что у load_plan_kits)
# ---------------------------------------------------------------------------
def probe_kits() -> pd.DataFrame:
    return pd.DataFrame({
        "code": ["АТ-РД-АОВ-С-00", "АТ-РД-КЖ1-1-00", "АТ-РД-АПТ-1-00",
                 "мусорный шифр", "АТ-РД-КЖ1", ""],
        "name": ["Отопление и вентиляция", "Конструкции ЖБ. Корпус 1",
                 "Автоматическое пожаротушение", "Без названия", None, ""],
        "discipline": ["05_ОВ", "02_КР", "02_КР", "01_АР", "02_КР", ""],
        "section": ["ОВ", "КЖ", "АПТ", "АР", "КЖ", ""],
        "plan_status": ["", "План (не загружен)", "", "", "", ""],
        "due_date": [None, "2027-02-01", None, None, None, None],
        "due_comment": ["", "", "", "", "", ""],
        "updated_at": ["", "", "", "", "", ""],
        "updated_by": ["", "", "", "", "", ""],
    })


# ---------------------------------------------------------------------------
#  A. Порядок колонок
# ---------------------------------------------------------------------------
def part_columns() -> None:
    print("\nA. Колонки таблицы «График проектирования»")
    table = ds.build_schedule(probe_kits())
    got = list(table.columns)
    print(f"  Факт:  {', '.join(got)}")
    print(f"  По ТЗ: {', '.join(ORDER_ETALON)}")
    check("ровно 5 колонок", len(got) == 5, f"получено {len(got)}")
    check("порядок колонок ровно по списку ТЗ", got == ORDER_ETALON,
          f"получено {got}")
    check("SCHEDULE_COLUMNS совпадает с ТЗ",
          list(ds.SCHEDULE_COLUMNS) == ORDER_ETALON,
          f"получено {list(ds.SCHEDULE_COLUMNS)}")
    check("строк столько же, сколько в ведомости",
          len(table) == len(probe_kits()), f"{len(table)} vs {len(probe_kits())}")


# ---------------------------------------------------------------------------
#  B. «Здание» из 4-го блока шифра (общий справочник)
# ---------------------------------------------------------------------------
def part_building() -> None:
    print("\nB. «Здание» = 4-й блок шифра + общий BLOCK_OPTIONS")
    table = ds.build_schedule(probe_kits())
    got = table["Здание"].tolist()
    print(f"  Значения: {got}")
    check("АТ-РД-АОВ-С-00 → «Стилобат»", got[0] == "Стилобат", f"{got[0]!r}")
    check("АТ-РД-КЖ1-1-00 → «Корпус 1»", got[1] == "Корпус 1", f"{got[1]!r}")
    check("АТ-РД-АПТ-1-00 → «Корпус 1»", got[2] == "Корпус 1", f"{got[2]!r}")
    check("мусорный шифр → пустая строка", got[3] == "", f"{got[3]!r}")
    check("шифр без 4-го блока → пустая строка", got[4] == "", f"{got[4]!r}")
    check("пустой шифр → пустая строка", got[5] == "", f"{got[5]!r}")

    # Единый справочник: каждая позиция BLOCK_OPTIONS даёт свою подпись.
    bad = [(label, code, block_label_from_code(f"АТ-РД-КЖ1-{code}-00"))
           for label, code in BLOCK_OPTIONS.items()
           if block_label_from_code(f"АТ-РД-КЖ1-{code}-00") != label]
    check("все позиции BLOCK_OPTIONS дают свою подпись", not bad, f"{bad}")
    check("пустое/None не падает",
          block_label_from_code("") == ""
          and block_label_from_code(None) == "")

    src = (ROOT / "vitro" / "ui" / "design_schedule.py").read_text(
        encoding="utf-8")
    check("во вкладке нет своей копии словаря BLOCK_OPTIONS",
          "BLOCK_OPTIONS = {" not in src and '"Корпус 1"' not in src)
    check("вкладка берёт подпись через block_label_from_code()",
          "block_label_from_code(" in src)
    check("вкладка импортирует справочник из vitro/ui/_filters.py",
          "from vitro.ui._filters import" in src)


# ---------------------------------------------------------------------------
#  C. Пустые значения — пустые строки
# ---------------------------------------------------------------------------
def part_empty_cells() -> None:
    print("\nC. Пустые значения не превращаются в «nan»/«None»")
    table = ds.build_schedule(probe_kits())
    bad = []
    for column in table.columns:
        for value in table[column].tolist():
            if not isinstance(value, str):
                bad.append(f"{column}: не строка — {type(value).__name__}")
            elif value.strip().lower() in ("nan", "none", "nat"):
                bad.append(f"{column}: {value!r}")
    check("все ячейки — строки, без «nan»/«None»", not bad, f"{bad[:4]}")
    check("пустое наименование → «»",
          table["Наименование основного комплекта"].tolist()[4] == "",
          f"{table['Наименование основного комплекта'].tolist()[4]!r}")
    check("пустая дисциплина → «»",
          table["Дисциплина"].tolist()[5] == "",
          f"{table['Дисциплина'].tolist()[5]!r}")
    check("пустая ведомость → пустая таблица с 5 колонками",
          list(ds.build_schedule(pd.DataFrame()).columns) == ORDER_ETALON
          and len(ds.build_schedule(pd.DataFrame())) == 0)


# ---------------------------------------------------------------------------
#  D. Фильтры
# ---------------------------------------------------------------------------
def part_filters() -> None:
    print("\nD. Фильтры вкладки (дисциплина / раздел / здание / поиск)")
    table = ds.build_schedule(probe_kits())

    check("пустой выбор = все строки",
          len(ds.filter_schedule(table)) == len(table)
          and len(ds.filter_schedule(table, (), (), (), "")) == len(table))

    by_disc = ds.filter_schedule(table, disciplines=("02_КР",))
    check("«Дисциплина» = 02_КР → 3 строки КР",
          by_disc["Шифр РД"].tolist() == ["АТ-РД-КЖ1-1-00",
                                          "АТ-РД-АПТ-1-00", "АТ-РД-КЖ1"],
          f"{by_disc['Шифр РД'].tolist()}")

    by_sect = ds.filter_schedule(table, sections=("АПТ",))
    check("«Раздел» = АПТ → 1 строка",
          by_sect["Шифр РД"].tolist() == ["АТ-РД-АПТ-1-00"],
          f"{by_sect['Шифр РД'].tolist()}")

    by_build = ds.filter_schedule(table, buildings=("Корпус 1",))
    check("«Здание» = Корпус 1 → 2 строки (КЖ1 и АПТ)",
          by_build["Шифр РД"].tolist() == ["АТ-РД-КЖ1-1-00",
                                          "АТ-РД-АПТ-1-00"],
          f"{by_build['Шифр РД'].tolist()}")

    by_stilo = ds.filter_schedule(table, buildings=("Стилобат",))
    check("«Здание» = Стилобат → 1 строка",
          by_stilo["Шифр РД"].tolist() == ["АТ-РД-АОВ-С-00"],
          f"{by_stilo['Шифр РД'].tolist()}")

    by_code = ds.filter_schedule(table, query="кж1")
    check("поиск «кж1» (нижний регистр) → по шифру",
          by_code["Шифр РД"].tolist() == ["АТ-РД-КЖ1-1-00", "АТ-РД-КЖ1"],
          f"{by_code['Шифр РД'].tolist()}")
    by_name = ds.filter_schedule(table, query="ПОЖАРОТУШЕНИЕ")
    check("поиск по наименованию без учёта регистра",
          by_name["Шифр РД"].tolist() == ["АТ-РД-АПТ-1-00"],
          f"{by_name['Шифр РД'].tolist()}")
    check("поиск без совпадений → пусто (не падает)",
          len(ds.filter_schedule(table, query="нет-такого")) == 0)
    check("поиск пробелами = без поиска",
          len(ds.filter_schedule(table, query="   ")) == len(table))

    combo = ds.filter_schedule(table, disciplines=("02_КР",), sections=("КЖ",),
                               buildings=("Корпус 1",), query="кж1")
    check("комбинация фильтров → 1 строка (КЖ1, корпус 1)",
          combo["Шифр РД"].tolist() == ["АТ-РД-КЖ1-1-00"],
          f"{combo['Шифр РД'].tolist()}")

    opts = ds.building_options(table)
    print(f"  «Здание» варианты: {opts}")
    check("варианты «Здание» — из среза, в порядке BLOCK_OPTIONS",
          opts == ["Корпус 1", "Стилобат"], f"{opts}")
    check("пустой срез фильтруется без падения",
          ds.filter_schedule(pd.DataFrame(columns=ORDER_ETALON),
                             ("02_КР",), ("КЖ",), ("Корпус 1",), "кж")
          is not None
          and len(ds.filter_schedule(pd.DataFrame(columns=ORDER_ETALON),
                                     ("02_КР",), ("КЖ",), ("Корпус 1",),
                                     "кж")) == 0)


# ---------------------------------------------------------------------------
#  E. Имя файла и XLSX
# ---------------------------------------------------------------------------
def part_export() -> None:
    print("\nE. Выгрузка в Excel")
    name = export_filename(ds.EXPORT_WHAT)
    print(f"  Имя файла: {name}")
    code = getattr(config, "PROJECT_CODE", "")
    if code:
        check(f"имя файла начинается с «{code}_»",
              name.startswith(f"{code}_"), f"{name!r}")
    else:
        print("  (в .env нет PROJECT_CODE — проверка префикса пропущена)")
    check("имя файла содержит «График проектирования» и .xlsx",
          "График проектирования" in name and name.endswith(".xlsx"),
          f"{name!r}")

    src = (ROOT / "vitro" / "ui" / "design_schedule.py").read_text(
        encoding="utf-8")
    check("вкладка собирает имя только через export_filename()",
          "file_name=export_filename(" in src)

    table = ds.build_schedule(probe_kits())
    filtered = ds.filter_schedule(table, disciplines=("02_КР",))
    data = ds.build_export(filtered)
    import openpyxl  # noqa: PLC0415 — нужен только здесь

    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb.active
    header = [ws.cell(row=1, column=i + 1).value
              for i in range(ws.max_column)]
    print(f"  Заголовки листа: {header}")
    check("XLSX: 5 колонок в порядке ТЗ", header == ORDER_ETALON,
          f"{header}")
    check("XLSX: строк столько же, сколько отфильтровано",
          ws.max_row - 1 == len(filtered),
          f"{ws.max_row - 1} vs {len(filtered)}")
    check("XLSX: пустой срез не падает",
          len(ds.build_export(table.iloc[0:0])) > 0)


# ---------------------------------------------------------------------------
#  F. AppTest
# ---------------------------------------------------------------------------
def make_copy(target: Path) -> None:
    """VACUUM INTO боевой БД (только чтение) → копия target."""
    src = sqlite3.connect(f"file:{ROOT / 'data' / 'vitro.db'}?mode=ro",
                          uri=True)
    try:
        src.execute("VACUUM INTO ?", (str(target),))
    finally:
        src.close()


def insert_kits(copy_path: Path) -> None:
    """3 синтетические строки plan_kits — только в копию."""
    conn = sqlite3.connect(copy_path)
    try:
        conn.executemany(
            "INSERT INTO plan_kits (code, name, discipline, section, "
            "plan_status, due_date, due_comment, updated_at, updated_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("АТ-РД-АОВ-С-00", "Отопление и вентиляция", "05_ОВ",
                 "ОВ", "", None, "", "", ""),
                ("АТ-РД-КЖ1-1-00", "Конструкции ЖБ. Корпус 1", "02_КР",
                 "КЖ", "", "2027-02-01", "", "", ""),
                ("АТ-РД-АПТ-1-00", "Автоматическое пожаротушение", "02_КР",
                 "АПТ", "", None, "", "", ""),
            ])
        conn.commit()
    finally:
        conn.close()


def part_apptest(db_empty: Path, db_kits: Path) -> None:
    print("\nF. AppTest приложения")
    import streamlit  # noqa: PLC0415
    from streamlit.testing.v1 import AppTest  # noqa: PLC0415
    from vitro import sqlite_db  # noqa: PLC0415

    print(f"  Streamlit: {streamlit.__version__}")

    # --- пустой plan_kits (копия боевой БД) ------------------------------
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=1800)
    at.run()
    exc = [str(getattr(e, "value", e))[:200] for e in at.exception]
    check("старт приложения: 0 исключений", not exc, f"{exc[:2]}")

    options = list(at.radio[0].options)
    print(f"  Вкладок: {len(options)}")
    check("11 вкладок", len(options) == 11, f"{len(options)}: {options}")
    check("новая вкладка — вторая, сразу после «Плана выдачи»",
          options[0] == "📅 План выдачи"
          and options[1] == "📅 График проектирования",
          f"{options[:3]}")

    at.radio[0].set_value("📅 График проектирования").run()
    exc = [str(getattr(e, "value", e))[:200] for e in at.exception]
    check("пустой plan_kits: 0 исключений", not exc, f"{exc[:2]}")
    infos = [str(getattr(i, "value", "")) for i in at.info]
    print(f"  info: {infos[:2]}")
    check("пустой plan_kits: видно сообщение «Ведомость не загружена»",
          any("Ведомость не загружена" in t for t in infos), f"{infos[:2]}")
    check("пустой plan_kits: таблицы нет", len(at.dataframe) == 0,
          f"таблиц: {len(at.dataframe)}")
    check("пустой plan_kits: кнопки выгрузки нет",
          len(at.get("download_button")) == 0,
          f"кнопок: {len(at.get('download_button'))}")

    # --- копия с 3 синтетическими строками plan_kits ---------------------
    sqlite_db.DB_FULL_PATH = db_kits
    at2 = AppTest.from_file(str(ROOT / "app.py"), default_timeout=1800)
    at2.run()
    at2.radio[0].set_value("📅 График проектирования").run()
    exc = [str(getattr(e, "value", e))[:300] for e in at2.exception]
    check("синтетика: 0 исключений", not exc, f"{exc[:2]}")

    if not at2.dataframe:
        check("синтетика: таблица есть", False, "st.dataframe не найден")
        return
    view = at2.dataframe[0].value
    cols = list(view.columns)
    print(f"  Колонки таблицы: {cols}")
    print(f"  Строк: {len(view)}")
    check("синтетика: колонки в порядке ТЗ", cols == ORDER_ETALON, f"{cols}")
    check("синтетика: 3 строки", len(view) == 3, f"{len(view)}")
    check("синтетика: «Здание» заполнено из шифра",
          view["Здание"].tolist() == ["Стилобат", "Корпус 1", "Корпус 1"],
          f"{view['Здание'].tolist()}")
    check("синтетика: кнопка выгрузки есть",
          len(at2.get("download_button")) >= 1,
          f"кнопок: {len(at2.get('download_button'))}")

    # фильтры вкладки в живом приложении: «Здание» = Стилобат → 1 строка
    ms = {w.key: w for w in at2.multiselect}
    print(f"  Ключи мультиселектов: {list(ms)}")
    check("ключи фильтров с префиксом ds_",
          all(k and k.startswith("ds_") for k in ms) and "ds_building" in ms,
          f"{list(ms)}")
    if "ds_building" in ms:
        ms["ds_building"].set_value(["Стилобат"]).run()
        exc = [str(getattr(e, "value", e))[:200] for e in at2.exception]
        check("фильтр «Здание»: 0 исключений", not exc, f"{exc[:2]}")
        if at2.dataframe:
            check("фильтр «Здание» = Стилобат → 1 строка",
                  len(at2.dataframe[0].value) == 1,
                  f"{len(at2.dataframe[0].value)}")
        else:
            check("фильтр «Здание» = Стилобат → 1 строка", False,
                  "таблицы нет")


def cleanup_stale() -> None:
    """Прошлые копии этого скрипта в data/_tmp (свой префикс — чужие не трогаем)."""
    for stale in _TMP.glob("schedule_check_*.db*"):
        try:
            stale.unlink()
        except OSError:
            pass


def main() -> int:
    print("=" * 74)
    print("Проверка вкладки «📅 График проектирования» (П9)")
    print("=" * 74)
    cleanup_stale()
    part_columns()
    part_building()
    part_empty_cells()
    part_filters()
    part_export()

    try:
        make_copy(DB_EMPTY)
        make_copy(DB_KITS)
        insert_kits(DB_KITS)
        part_apptest(DB_EMPTY, DB_KITS)
    finally:
        # Копии удаляем best-effort: файл может остаться занятым до конца
        # процесса AppTest — тогда его подчистит следующий запуск (ниже).
        for p in (DB_EMPTY, DB_KITS):
            for suffix in ("", "-wal", "-shm"):
                try:
                    Path(str(p) + suffix).unlink(missing_ok=True)
                except OSError:
                    pass

    print("\n" + "=" * 74)
    total = PASSED + len(FAILS)
    if FAILS:
        print(f"ПРОВАЛ: {len(FAILS)} из {total} проверок не прошли")
        for name in FAILS:
            print(f"  - {name}")
        return 1
    print(f"ВСЁ ХОРОШО: {PASSED} проверок из {total} прошли")
    return 0


if __name__ == "__main__":
    sys.exit(main())
