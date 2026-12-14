#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка диаграммы Ганта вкладки «📅 График проектирования» (П10).

Что проверяется
---------------
A. Агрегация `gantt_rows()`: по каждому комплекту из среза —
   start = min(planned_date), end = max(planned_date) его чертежей;
   комплект без плановых дат на график не попадает (в таблице остаётся);
   порядок строк — по зданию (порядок BLOCK_OPTIONS), внутри — по шифру;
   пустой срез не падает.
B. Фигура `build_gantt()`: горизонтальные `go.Bar` (orientation="h",
   base = начало, x = длительность), по трейсу на дисциплину с легендой;
   последний трейс — ромбики «Срок готовности» (symbol="diamond") на
   дату due_date; комплект с одной датой — полоса минимальной длины
   (1 день); комплект без дат отсутствует среди y-меток; высота
   ~24 px на строку + 160, не выше 1200; пустой срез не падает.
C. Цвета дисциплин устойчивы: два вызова дают одинаковую раскладку,
   порядок входного списка не влияет, разные дисциплины — разные цвета;
   при сужении фильтра цвет дисциплины не меняется (color_map всей
   ведомости).
D. Предел показа: при 282 комплектах — обрезка, meta.truncated,
   height ≤ 1200, подпись «сузьте фильтры» есть в коде вкладки.
E. AppTest: старт приложения → 11 вкладок, вкладка «График
   проектирования» на копии БД (VACUUM INTO в data/_tmp/) с
   синтетическими plan_kits + plan_drawings → 0 исключений, на графике
   видны трейсы (бары дисциплин + ромбики), таблица на месте, фильтр
   «Здание» фильтрует и график, и таблицу; копия с пустыми датами →
   сообщение «Нет плановых дат» и 0 исключений, графика нет.

База: боевая `data/vitro.db` открывается ТОЛЬКО на чтение и копируется
штатным SQLite-механизмом VACUUM INTO; синтетика пишется только в
копии в `data/_tmp/` (боевые `plan_kits`/`plan_drawings` пусты и не
трогаются).

Запуск:
    .venv\\Scripts\\python.exe scripts\\check_schedule_gantt.py
Итог: 0 — все проверки прошли, 1 — есть провал.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Streamlit/AppTest пишут во временный каталог: TEMP системы в песочнице
# бывает недоступен — уводим внутрь проекта (как в check_schedule_tab.py).
_TMP = ROOT / "data" / "_tmp"
_TMP.mkdir(parents=True, exist_ok=True)
for _var in ("TMP", "TEMP", "TMPDIR"):
    os.environ[_var] = str(_TMP)

import pandas as pd  # noqa: E402

# Копии БД: «с синтетикой и датами» и «с синтетикой без дат».
# SQLITE_PATH выставляем ДО импорта vitro.sqlite_db: AppTest стартует на
# копии, а не на боевой базе (init_db пишет схему).
_UID = uuid.uuid4().hex[:8]
DB_DATES = _TMP / f"gantt_check_dates_{_UID}.db"
DB_NODATES = _TMP / f"gantt_check_nodates_{_UID}.db"
os.environ["SQLITE_PATH"] = str(DB_DATES)

from vitro.ui import design_schedule as ds  # noqa: E402
from vitro.ui._filters import BLOCK_OPTIONS, block_label_from_code  # noqa: E402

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
#  Синтетический срез: 2 комплекта с датами (разные дисциплины и здания),
#  1 комплект без плановых дат
# ---------------------------------------------------------------------------
def probe_kits() -> pd.DataFrame:
    return pd.DataFrame({
        "code": ["АТ-РД-КЖ1-1-00", "АТ-РД-АОВ-С-00", "АТ-РД-КЖ11-1-00"],
        "name": ["Конструкции ЖБ. Корпус 1", "Отопление и вентиляция",
                 "Комплект без плановых дат"],
        "discipline": ["02_КР", "05_ОВ", "02_КР"],
        "section": ["КЖ", "ОВ", "КЖ"],
        "plan_status": ["План (не загружен)", "", ""],
        "due_date": ["2027-02-01", None, "2027-03-01"],
        "due_comment": ["", "", ""],
        "updated_at": ["", "", ""],
        "updated_by": ["", "", ""],
    })


def probe_drawings() -> pd.DataFrame:
    return pd.DataFrame({
        "id": [1, 2, 3, 4, 5],
        "kit_code": ["АТ-РД-КЖ1-1-00", "АТ-РД-КЖ1-1-00", "АТ-РД-КЖ1-1-00",
                     "АТ-РД-АОВ-С-00", "АТ-РД-КЖ11-1-00"],
        "sheet_no": ["10.01", "10.02", "10.03", "СО", "1"],
        "title": ["Лист 1", "Лист 2", "Лист 3", "Лист 4", "Лист 5"],
        "discipline": ["02_КР", "02_КР", "02_КР", "05_ОВ", "02_КР"],
        "section": ["КЖ", "КЖ", "КЖ", "ОВ", "КЖ"],
        "qty": [1, 1, 1, 1, 1],
        "planned_date": ["2027-01-10", "2027-01-20", "",
                         "2027-01-15", ""],
        "source": ["excel"] * 5,
        "source_file": ["v.xlsx"] * 5,
        "uploaded_at": ["", "", "", "", ""],
        "uploaded_by": ["", "", "", "", ""],
    })


# ---------------------------------------------------------------------------
#  A. Агрегация
# ---------------------------------------------------------------------------
def part_rows() -> None:
    print("\nA. Агрегация полос: min/max плановых дат по чертежам комплекта")
    rows = ds.gantt_rows(probe_kits(), probe_drawings())
    print(f"  Строк на графике: {len(rows)} ({rows['code'].tolist()})")
    check("комплект без плановых дат в график не попал",
          "АТ-РД-КЖ11-1-00" not in rows["code"].tolist(),
          f"{rows['code'].tolist()}")
    check("2 комплекта с датами → 2 строки", len(rows) == 2, f"{len(rows)}")

    if len(rows) == 2:
        k1 = rows[rows["code"] == "АТ-РД-КЖ1-1-00"].iloc[0]
        print(f"  КЖ1: start={k1['start']} end={k1['end']} due={k1['due']}")
        check("start = min(planned_date) чертежей комплекта",
              k1["start"] == date(2027, 1, 10), f"{k1['start']!r}")
        check("end = max(planned_date) чертежей комплекта",
              k1["end"] == date(2027, 1, 20), f"{k1['end']!r}")
        check("due = срок готовности комплекта",
              k1["due"] == date(2027, 2, 1), f"{k1['due']!r}")
        check("sheets = число строк ведомости чертежей комплекта",
              int(k1["sheets"]) == 3, f"{k1['sheets']!r}")
        k2 = rows[rows["code"] == "АТ-РД-АОВ-С-00"].iloc[0]
        check("комплект с одной датой: start == end",
              k2["start"] == k2["end"] == date(2027, 1, 15),
              f"{k2['start']!r}/{k2['end']!r}")
        check("нет срока готовности → due пустой",
              k2["due"] is None, f"{k2['due']!r}")

    # Порядок строк: Корпус 1 раньше Стилобата (порядок BLOCK_OPTIONS).
    check("здание считается из 4-го блока шифра",
          rows["building"].tolist() == [block_label_from_code("АТ-РД-КЖ1-1-00"),
                                        block_label_from_code("АТ-РД-АОВ-С-00")],
          f"{rows['building'].tolist()}")
    order = list(BLOCK_OPTIONS)
    check("порядок зданий — как в BLOCK_OPTIONS",
          order.index(rows["building"].iloc[0])
          < order.index(rows["building"].iloc[1]),
          f"{rows['building'].tolist()}")

    # Пустой срез и пустые чертежи — не падают.
    check("пустой срез комплектов не падает",
          len(ds.gantt_rows(pd.DataFrame(), probe_drawings())) == 0)
    check("пустая ведомость чертежей не падает",
          len(ds.gantt_rows(probe_kits(), pd.DataFrame())) == 0)
    check("без дат вообще → пустая таблица строк",
          len(ds.gantt_rows(probe_kits(),
                            probe_drawings().assign(planned_date=""))) == 0)
    check("None вместо срезов не падает",
          len(ds.gantt_rows(None, None)) == 0)


# ---------------------------------------------------------------------------
#  B. Фигура
# ---------------------------------------------------------------------------
def _bars(fig) -> list:
    return [t for t in fig.data if t.type == "bar"]


def _markers(fig) -> list:
    return [t for t in fig.data if t.type == "scatter"]


def _y_of(fig, code: str):
    """Найти трейс-бар и индекс, где y == code."""
    for trace in _bars(fig):
        ys = [str(v) for v in trace.y]
        if code in ys:
            return trace, ys.index(code)
    return None, -1


def part_figure() -> None:
    print("\nB. Фигура: бары дисциплин + ромбики «Срок готовности»")
    fig = ds.build_gantt(probe_kits(), probe_drawings())
    print(f"  Трейсов: {len(fig.data)} — "
          f"{[(t.type, t.name) for t in fig.data]}")
    bars = _bars(fig)
    marks = _markers(fig)
    check("есть горизонтальные бары (orientation='h')",
          len(bars) == 2 and all(t.orientation == "h" for t in bars),
          f"{[(t.type, t.orientation) for t in fig.data]}")
    check("на дисциплину — свой трейс с легендой",
          sorted(t.name for t in bars) == ["02_КР", "05_ОВ"],
          f"{[t.name for t in bars]}")
    check("у всех баров showlegend=True",
          all(t.showlegend for t in bars))
    check("ромбики — отдельный трейс с именем «Срок готовности»",
          len(marks) == 1 and marks[0].name == "Срок готовности",
          f"{[(t.type, t.name) for t in fig.data]}")
    if marks:
        check("ромбик: symbol='diamond'",
              marks[0].marker.symbol == "diamond",
              f"{marks[0].marker.symbol!r}")
        check("ромбик: контрастный цвет", marks[0].marker.color == "#E53935",
              f"{marks[0].marker.color!r}")
        check("ромбики — на дату due_date",
              [str(v)[:10] for v in marks[0].x] == ["2027-02-01"],
              f"{list(marks[0].x)}")
        check("ромбик есть только у комплектов со сроком готовности",
              list(marks[0].y) == ["АТ-РД-КЖ1-1-00"], f"{list(marks[0].y)}")

    # Полоса КЖ1: 2027-01-10 → 2027-01-20 = 10 дней.
    k1, idx = _y_of(fig, "АТ-РД-КЖ1-1-00")
    check("бар КЖ1 найден", k1 is not None)
    if k1 is not None:
        base = k1.base
        print(f"  КЖ1: base={base[idx]!r} x={k1.x[idx]!r}")
        check("база бара = самая ранняя плановая дата",
              str(base[idx])[:10] == "2027-01-10", f"{base[idx]!r}")
        check("длина бара = 10 дней",
              int(k1.x[idx]) == 10 * ds.MS_PER_DAY, f"{k1.x[idx]!r}")
        check("подсказка по-русски: есть «Плановая дата» и «Срок готовности»",
              "Плановая дата" in k1.hovertemplate
              and "Срок готовности" in k1.hovertemplate
              and "Наименование" in k1.hovertemplate,
              k1.hovertemplate[:120])
        cd = k1.customdata[idx]
        check("customdata: наименование / дисциплина / здание / чертежей",
              list(cd)[:4] == ["Конструкции ЖБ. Корпус 1", "02_КР",
                               "Корпус 1", 3],
              f"{list(cd)[:4]}")

    # Комплект с одной датой — минимальная видимая полоса (1 день).
    k2, idx2 = _y_of(fig, "АТ-РД-АОВ-С-00")
    check("бар ОВ найден", k2 is not None)
    if k2 is not None:
        check("одна дата → полоса 1 день",
              int(k2.x[idx2]) == ds.MS_PER_DAY, f"{k2.x[idx2]!r}")

    # Комплект без дат отсутствует на графике (в т.ч. среди y-меток).
    all_y = {str(v) for t in fig.data for v in (t.y or [])}
    check("комплект без плановых дат отсутствует на графике",
          "АТ-РД-КЖ11-1-00" not in all_y, f"{sorted(all_y)}")
    check("комплект без дат отсутствует и в метках y",
          "АТ-РД-КЖ11-1-00" not in list(fig.layout.yaxis.categoryarray or []),
          f"{list(fig.layout.yaxis.categoryarray or [])}")

    # Оси: даты по X, подписи зданий-заголовков.
    check("ось X — даты с русским форматом",
          fig.layout.xaxis.type == "date"
          and fig.layout.xaxis.tickformat == "%d.%m.%Y",
          f"{fig.layout.xaxis.type}/{fig.layout.xaxis.tickformat}")
    headers = [a.text for a in fig.layout.annotations]
    check("подписи зданий-заголовков есть",
          any("Корпус 1" in str(t) for t in headers)
          and any("Стилобат" in str(t) for t in headers), f"{headers}")
    cat = list(fig.layout.yaxis.categoryarray or [])
    check("порядок строк сверху вниз: Корпус 1 → Стилобат",
          cat[-1] == "▸ Корпус 1" and cat[1] == "▸ Стилобат",
          f"{cat}")

    # Высота: 24 px на строку + 160.
    rows_total = len(cat)
    expected = ds.GANTT_BASE_PX + ds.GANTT_ROW_PX * rows_total
    check("высота = 160 + 24 × строк", int(fig.layout.height) == expected,
          f"{fig.layout.height} vs {expected}")

    # Пустой срез: пустая фигура, без исключений.
    empty = ds.build_gantt(pd.DataFrame(), pd.DataFrame())
    check("пустой срез: 0 трейсов, без исключений",
          len(empty.data) == 0 and empty.layout.meta.get("total") == 0,
          f"{len(empty.data)}")


# ---------------------------------------------------------------------------
#  C. Цвета дисциплин
# ---------------------------------------------------------------------------
def part_colors() -> None:
    print("\nC. Цвета дисциплин — устойчивая раскладка")
    fig1 = ds.build_gantt(probe_kits(), probe_drawings())
    fig2 = ds.build_gantt(probe_kits(), probe_drawings())
    layout1 = [(t.type, t.name, list(t.y), list(t.x), getattr(t, "marker", None)
                and t.marker.color) for t in fig1.data]
    layout2 = [(t.type, t.name, list(t.y), list(t.x), getattr(t, "marker", None)
                and t.marker.color) for t in fig2.data]
    print(f"  Цвета: "
          f"{[(t.name, t.marker.color) for t in _bars(fig1)]}")
    check("два вызова → одинаковая раскладка (трейсы, цвета, строки)",
          layout1 == layout2)
    check("у дисциплин разные цвета",
          len({t.marker.color for t in _bars(fig1)}) == len(_bars(fig1)),
          f"{[t.marker.color for t in _bars(fig1)]}")

    # Порядок входного списка не влияет на раскладку цветов.
    a = ds.discipline_colors(["05_ОВ", "02_КР", "01_АР"])
    b = ds.discipline_colors(["01_АР", "02_КР", "05_ОВ"])
    check("порядок дисциплин на входе не меняет цвета", a == b, f"{a} vs {b}")
    named = {k: v for k, v in a.items() if k}
    check("один цвет на дисциплину (все цвета различны)",
          len(named) == 3 and len(set(named.values())) == 3, f"{a}")

    # При сужении фильтра цвет дисциплины не «прыгает» (color_map всей
    # ведомости передаётся в build_gantt).
    full_colors = ds.discipline_colors(probe_kits()["discipline"].tolist())
    narrow_kits = probe_kits().iloc[[0]]  # только КЖ1 (02_КР)
    narrow = ds.build_gantt(narrow_kits, probe_drawings(),
                            color_map=full_colors)
    narrow_bars = _bars(narrow)
    check("после сужения фильтра цвет дисциплины прежний",
          len(narrow_bars) == 1
          and narrow_bars[0].marker.color == full_colors["02_КР"],
          f"{[(t.name, t.marker.color) for t in narrow_bars]} "
          f"vs {full_colors.get('02_КР')}")
    check("пустая дисциплина получает отдельный цвет",
          ds.NO_DISCIPLINE in ds.discipline_colors(["02_КР", ""]),
          f"{ds.discipline_colors(['02_КР', ''])}")


# ---------------------------------------------------------------------------
#  D. Предел показов (282 комплекта)
# ---------------------------------------------------------------------------
def part_limit() -> None:
    print("\nD. Предел высоты 1200 px и показ первых N строк")
    n = 282
    kits = pd.DataFrame({
        "code": [f"АТ-РД-КЖ1-1-{i:03d}" for i in range(n)],
        "name": [f"Комплект {i}" for i in range(n)],
        "discipline": ["02_КР"] * n,
        "section": ["КЖ"] * n,
        "plan_status": [""] * n,
        "due_date": ["2027-02-01"] * n,
    })
    drawings = pd.DataFrame({
        "kit_code": [f"АТ-РД-КЖ1-1-{i:03d}" for i in range(n)],
        "planned_date": ["2027-01-10"] * n,
    })
    fig = ds.build_gantt(kits, drawings)
    meta = fig.layout.meta or {}
    print(f"  meta={meta}, height={fig.layout.height}")
    check("282 комплекта: показаны не все", meta.get("truncated") is True,
          f"{meta}")
    check("282 комплекта: meta.total = 282", meta.get("total") == n,
          f"{meta.get('total')}")
    check("282 комплекта: height ≤ 1200", int(fig.layout.height) <= ds.GANTT_MAX_HEIGHT,
          f"{fig.layout.height}")
    check("282 комплекта: строк ≤ предела", meta.get("shown", 0) > 0
          and meta.get("shown", 0) < n, f"{meta.get('shown')}")
    check("282 комплекта: meta.shown совпадает с числом баров",
          sum(len(t.y) for t in _bars(fig)) == meta.get("shown"),
          f"{sum(len(t.y) for t in _bars(fig))} vs {meta.get('shown')}")
    src = (ROOT / "vitro" / "ui" / "design_schedule.py").read_text(
        encoding="utf-8")
    check("подпись «сузьте фильтры» есть во вкладке",
          "сузьте фильтры" in src)
    check("ключ графика ds_gantt уникален (одно вхождение в plotly_chart)",
          src.count('st.plotly_chart(fig, width="stretch", key=KEY_GANTT)') == 1
          and 'KEY_GANTT = "ds_gantt"' in src)
    check("подписи трейсов и подсказок — по-русски",
          "Срок готовности" in src and "Плановая дата" in src
          and "Дисциплина" in src)


# ---------------------------------------------------------------------------
#  E. AppTest
# ---------------------------------------------------------------------------
def make_copy(target: Path) -> None:
    """VACUUM INTO боевой БД (только чтение) → копия target."""
    src = sqlite3.connect(f"file:{ROOT / 'data' / 'vitro.db'}?mode=ro",
                          uri=True)
    try:
        src.execute("VACUUM INTO ?", (str(target),))
    finally:
        src.close()


def insert_synthetic(copy_path: Path, with_dates: bool) -> None:
    """Синтетические plan_kits + plan_drawings — только в копию."""
    conn = sqlite3.connect(copy_path)
    try:
        conn.executemany(
            "INSERT INTO plan_kits (code, name, discipline, section, "
            "plan_status, due_date, due_comment, updated_at, updated_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("АТ-РД-КЖ1-1-00", "Конструкции ЖБ. Корпус 1", "02_КР",
                 "КЖ", "План (не загружен)", "2027-02-01", "", "", ""),
                ("АТ-РД-АОВ-С-00", "Отопление и вентиляция", "05_ОВ",
                 "ОВ", "", None, "", "", ""),
                ("АТ-РД-АР-2-00", "Архитектурные решения", "01_АР",
                 "АР", "", "2027-01-25", "", "", ""),
                ("АТ-РД-КЖ1-1-99", "Комплект без плановых дат", "02_КР",
                 "КЖ", "", "2027-03-01", "", "", ""),
            ])
        dates = (["2027-01-10", "2027-01-20", "2027-01-15", "2027-01-05",
                  "", ""]
                 if with_dates
                 else ["", "", "", "", "", ""])
        conn.executemany(
            "INSERT INTO plan_drawings (kit_code, sheet_no, title, "
            "discipline, section, qty, planned_date, source, source_file, "
            "uploaded_at, uploaded_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("АТ-РД-КЖ1-1-00", "10.01", "Лист 1", "02_КР", "КЖ", 1,
                 dates[0], "excel", "v.xlsx", "", ""),
                ("АТ-РД-КЖ1-1-00", "10.02", "Лист 2", "02_КР", "КЖ", 1,
                 dates[1], "excel", "v.xlsx", "", ""),
                ("АТ-РД-АОВ-С-00", "СО", "Лист 3", "05_ОВ", "ОВ", 1,
                 dates[2], "excel", "v.xlsx", "", ""),
                ("АТ-РД-АР-2-00", "1", "Лист 4", "01_АР", "АР", 1,
                 dates[3], "excel", "v.xlsx", "", ""),
                ("АТ-РД-КЖ1-1-99", "1", "Лист 5", "02_КР", "КЖ", 1,
                 dates[4], "excel", "v.xlsx", "", ""),
                ("АТ-РД-КЖ1-1-99", "2", "Лист 6", "02_КР", "КЖ", 1,
                 dates[5], "excel", "v.xlsx", "", ""),
            ])
        conn.commit()
    finally:
        conn.close()


def _chart_specs(at) -> list[dict]:
    """Plotly-графики AppTest → разобранные JSON-спеки."""
    specs = []
    for element in at.get("plotly_chart"):
        try:
            specs.append(json.loads(element.proto.spec))
        except (ValueError, AttributeError):
            pass
    return specs


def part_apptest(db_dates: Path, db_nodates: Path) -> None:
    print("\nE. AppTest приложения")
    import streamlit  # noqa: PLC0415
    from streamlit.testing.v1 import AppTest  # noqa: PLC0415
    from vitro import sqlite_db  # noqa: PLC0415

    print(f"  Streamlit: {streamlit.__version__}")

    # --- копия с плановыми датами ---------------------------------------
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=1800)
    at.run()
    exc = [str(getattr(e, "value", e))[:200] for e in at.exception]
    check("старт приложения: 0 исключений", not exc, f"{exc[:2]}")
    options = list(at.radio[0].options)
    print(f"  Вкладок: {len(options)}")
    check("11 вкладок", len(options) == 11, f"{len(options)}: {options}")
    check("вкладка «График проектирования» — вторая",
          options[1] == "📅 График проектирования", f"{options[:3]}")

    sqlite_db.DB_FULL_PATH = db_dates
    at2 = AppTest.from_file(str(ROOT / "app.py"), default_timeout=1800)
    at2.run()
    at2.radio[0].set_value("📅 График проектирования").run()
    exc = [str(getattr(e, "value", e))[:300] for e in at2.exception]
    check("синтетика с датами: 0 исключений", not exc, f"{exc[:2]}")

    specs = _chart_specs(at2)
    print(f"  Графиков Plotly: {len(specs)}")
    check("на вкладке есть график Plotly", len(specs) >= 1)
    traces = specs[0].get("data", []) if specs else []
    names = [str(t.get("name")) for t in traces]
    print(f"  Трейсы: {[(t.get('type'), t.get('name')) for t in traces]}")
    check("на графике видны трейсы баров и ромбиков",
          any(t.get("type") == "bar" for t in traces)
          and any(t.get("type") == "scatter" for t in traces))
    check("трейс «Срок готовности» есть",
          "Срок готовности" in names, f"{names}")
    check("легенда по дисциплинам: 3 трейса баров",
          sum(1 for t in traces if t.get("type") == "bar") == 3,
          f"{names}")
    bar_ys = [str(y) for t in traces if t.get("type") == "bar"
              for y in (t.get("y") or [])]
    check("комплект без дат отсутствует на графике",
          "АТ-РД-КЖ1-1-99" not in bar_ys, f"{bar_ys}")
    meta = (specs[0].get("layout", {}) or {}).get("meta") or {}
    check("meta графика: total=3, shown=3", meta.get("total") == 3
          and meta.get("shown") == 3, f"{meta}")
    check("ключ ds_gantt: без DuplicateElementId",
          len(at2.get("plotly_chart")) == 1,
          f"{len(at2.get('plotly_chart'))}")

    check("таблица на месте (4 комплекта, без фильтра)",
          len(at2.dataframe) >= 1 and len(at2.dataframe[0].value) == 4,
          f"{len(at2.dataframe[0].value) if at2.dataframe else 'нет таблицы'}")

    # Фильтр «Здание» = Стилобат → 1 строка и 1 дисциплина на графике.
    ms = {w.key: w for w in at2.multiselect}
    if "ds_building" in ms:
        ms["ds_building"].set_value(["Стилобат"]).run()
        exc = [str(getattr(e, "value", e))[:200] for e in at2.exception]
        check("фильтр «Здание»: 0 исключений", not exc, f"{exc[:2]}")
        spec2 = _chart_specs(at2)
        bars2 = [t for t in (spec2[0].get("data", []) if spec2 else [])
                 if t.get("type") == "bar"]
        check("фильтр «Здание» фильтрует график (только ОВ)",
              len(bars2) == 1 and bars2[0].get("name") == "05_ОВ",
              f"{[t.get('name') for t in bars2]}")
        check("фильтр «Здание» фильтрует и таблицу (1 строка)",
              len(at2.dataframe) >= 1 and len(at2.dataframe[0].value) == 1,
              f"{len(at2.dataframe[0].value) if at2.dataframe else 'нет'}")
        # Ромбика нет — у ОВ нет срока готовности.
        check("у ОВ нет ромбика (due_date пуст)",
              not any(t.get("type") == "scatter"
                      for t in (spec2[0].get("data", []) if spec2 else [])),
              f"{[t.get('type') for t in (spec2[0].get('data', []) if spec2 else [])]}")
    else:
        check("фильтр ds_building найден", False, f"{list(ms)}")

    # --- копия с синтетикой без плановых дат ------------------------------
    sqlite_db.DB_FULL_PATH = db_nodates
    at3 = AppTest.from_file(str(ROOT / "app.py"), default_timeout=1800)
    at3.run()
    at3.radio[0].set_value("📅 График проектирования").run()
    exc = [str(getattr(e, "value", e))[:300] for e in at3.exception]
    check("пустые даты: 0 исключений", not exc, f"{exc[:2]}")
    infos = [str(getattr(i, "value", "")) for i in at3.info]
    print(f"  info: {infos[:2]}")
    check("пустые даты: сообщение «Нет плановых дат»",
          any("Нет плановых дат" in t for t in infos), f"{infos[:2]}")
    check("пустые даты: график не рисуется",
          len(at3.get("plotly_chart")) == 0,
          f"{len(at3.get('plotly_chart'))}")
    check("пустые даты: таблица осталась (4 комплекта)",
          len(at3.dataframe) >= 1 and len(at3.dataframe[0].value) == 4,
          f"{len(at3.dataframe[0].value) if at3.dataframe else 'нет'}")


def cleanup_stale() -> None:
    """Прошлые копии этого скрипта в data/_tmp (свой префикс — чужие не трогаем)."""
    for stale in _TMP.glob("gantt_check_*.db*"):
        try:
            stale.unlink()
        except OSError:
            pass


def main() -> int:
    print("=" * 74)
    print("Проверка диаграммы Ганта вкладки «📅 График проектирования» (П10)")
    print("=" * 74)
    cleanup_stale()
    part_rows()
    part_figure()
    part_colors()
    part_limit()

    try:
        make_copy(DB_DATES)
        make_copy(DB_NODATES)
        insert_synthetic(DB_DATES, with_dates=True)
        insert_synthetic(DB_NODATES, with_dates=False)
        part_apptest(DB_DATES, DB_NODATES)
    finally:
        for p in (DB_DATES, DB_NODATES):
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
