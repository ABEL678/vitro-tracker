#!/usr/bin/env python3
"""
Проверка таблицы «Все замечания — все авторы» (вкладка «Авторы», П3).

Проверяет на синтетическом DataFrame (без БД, без Streamlit-рантайма):
A. Порядок колонок строго по ТЗ владельца:
   Дисциплина, Комплект, Лист, Статус листа, ID, Замечание, Витро,
   Статус замечания, Создано, Категория.
B. «Создано» — настоящий datetime в МСК: 2026-10-15T14:43:15Z → 15.10.2026 17:43.
C. Переход через сутки: 2026-10-31T21:30:00Z → 01.11.2026 00:30
   (сдвига на сутки нет, сортировка по времени верная).
D. Пустое/битое значение даты не роняет ни таблицу, ни выгрузку (NaT).
E. В таблице дата показывается через st.column_config.DatetimeColumn
   с format="DD.MM.YYYY HH:mm" и timezone="Europe/Moscow".
F. В Excel-выгрузке дата — настоящая дата Excel (не текст) с числовым
   форматом ячейки «DD.MM.YYYY HH:mm», заголовки — в порядке ТЗ.

Запуск:
    .venv\\Scripts\\python.exe scripts\\check_authors_table.py

Итог: 0 — все проверки прошли, 1 — есть провал.
"""

from __future__ import annotations

import io
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import openpyxl  # noqa: E402
import streamlit as st  # noqa: E402

from vitro.ui.authors import (  # noqa: E402
    _COMMENTS_COLUMNS,
    _CREATED_FMT,
    _MSK_TZ,
    _build_comments_view,
    _export_rows_to_excel,
)

# Порядок из ТЗ владельца — записан здесь буквально, чтобы проверка не
# подстраивалась под код (если порядок в authors.py поменяют — тест упадёт).
ORDER_ETALON = [
    "Дисциплина", "Комплект", "Лист", "Статус листа", "ID",
    "Замечание", "Витро", "Статус замечания", "Создано", "Категория",
]

DT_FMT_PY = "%d.%m.%Y %H:%M"

_fails: list[str] = []
_passed = 0


# ---------------------------------------------------------------------------
#  Мини-фреймворк проекта: check() + итог через sys.exit
# ---------------------------------------------------------------------------
def check(name: str, ok: bool, detail: str = "") -> bool:
    global _passed
    if ok:
        _passed += 1
        print(f"  OK   {name}")
    else:
        _fails.append(name)
        print(f"  FAIL {name}" + (f" — {detail}" if detail else ""))
    return ok


def probe_frame() -> pd.DataFrame:
    """Синтетический срез в том виде, в каком его отдаёт _load_all_categorized."""
    return pd.DataFrame({
        "id": [10, 11, 12, 13],
        "discipline": ["КЖ", "КЖ", "АР", "ОВ"],
        "complex": ["01-2026-КЖ1-1", "01-2026-КЖ1-1", "01-2026-АР2-3", "01-2026-ОВ3-1"],
        "sheet": ["Л-01", "Л-02", "Л-10", "Л-07"],
        "comment": ["Замечание 1", "Замечание 2", "Замечание 3", "Замечание 4"],
        "status": ["new", "in_work", "new", "rejected"],
        "doc_status": ["B", "B", "C", "B"],
        "created": [
            "2026-10-15T14:43:15Z",   # → 15.10.2026 17:43
            "2026-10-31T21:30:00Z",   # → 01.11.2026 00:30 (переход через сутки)
            None,                     # пусто — не должно ронять
            "не дата",                # мусор — не должно ронять
        ],
        "category": ["", "Принято/корректное", "", ""],
        "vitro_guid": ["guid-1", "guid-2", "guid-3", "guid-4"],
        "vitro_version": [1, 2, 1, 1],
    })


def shown(series: pd.Series) -> list[str]:
    """Как дату увидит пользователь: МСК + формат таблицы."""
    out = []
    for value in series:
        out.append("—" if pd.isna(value) else value.strftime(DT_FMT_PY))
    return out


def excel_bytes(view: pd.DataFrame) -> bytes:
    """Выгрузка без кэша Streamlit (в скрипте нет рантайма)."""
    fn = getattr(_export_rows_to_excel, "__wrapped__", _export_rows_to_excel)
    return fn(view)


def main() -> int:
    print("=" * 74)
    print("Проверка таблицы «Все замечания — все авторы» (vitro/ui/authors.py)")
    print("=" * 74)

    view = _build_comments_view(probe_frame())

    # --- A. Порядок колонок --------------------------------------------------
    print("\nA. Порядок колонок")
    order = list(view.columns)
    print(f"  Факт:   {', '.join(order)}")
    print(f"  По ТЗ:  {', '.join(ORDER_ETALON)}")
    check("порядок колонок ровно по списку ТЗ",
          order == ORDER_ETALON,
          f"получено {order}")
    check("порядок в _COMMENTS_COLUMNS совпадает с ТЗ",
          list(_COMMENTS_COLUMNS) == ORDER_ETALON,
          f"_COMMENTS_COLUMNS={list(_COMMENTS_COLUMNS)}")

    # --- B/C. Даты ----------------------------------------------------------
    print("\nB. Дата «Создано» — дата и время по Москве")
    dates = shown(view["Создано"])
    print(f"  ISO из БД: 2026-10-15T14:43:15Z → {dates[0]}")
    print(f"  ISO из БД: 2026-10-31T21:30:00Z → {dates[1]}")
    print(f"  пустое значение → {dates[2]} | мусор → {dates[3]}")
    check("2026-10-15T14:43:15Z → 15.10.2026 17:43",
          dates[0] == "15.10.2026 17:43", f"получено {dates[0]!r}")
    check("2026-10-31T21:30:00Z → 01.11.2026 00:30 (через сутки)",
          dates[1] == "01.11.2026 00:30", f"получено {dates[1]!r}")

    # --- D. Устойчивость -----------------------------------------------------
    print("\nC. Пустые и битые значения")
    check("пустое значение даты не роняет таблицу",
          pd.isna(view["Создано"].iloc[2]),
          f"получено {view['Создано'].iloc[2]!r}")
    check("мусор вместо даты не роняет таблицу",
          pd.isna(view["Создано"].iloc[3]),
          f"получено {view['Создано'].iloc[3]!r}")

    empty = _build_comments_view(probe_frame().head(0))
    check("пустой DataFrame не роняет таблицу",
          list(empty.columns) == ORDER_ETALON, f"получено {list(empty.columns)}")
    check("пустой DataFrame сохраняет тип даты",
          pd.api.types.is_datetime64_any_dtype(empty["Создано"]),
          f"dtype={empty['Создано'].dtype}")

    # --- E. Тип данных и сортировка -----------------------------------------
    print("\nD. Тип данных, сортировка и фильтры")
    check("«Создано» — настоящий datetime, не строка",
          pd.api.types.is_datetime64_any_dtype(view["Создано"]),
          f"dtype={view['Создано'].dtype}")
    check("datetime в московском поясе",
          str(view["Создано"].dtype) == "datetime64[us, Europe/Moscow]"
          or getattr(view["Создано"].dt.tz, "key", None) == _MSK_TZ,
          f"dtype={view['Создано'].dtype}")
    ordered = view.sort_values("Создано")["Создано"].tolist()
    check("сортировка по дате идёт по времени, а не по строке",
          pd.isna(ordered[-1]) and ordered[0].strftime(DT_FMT_PY) == "15.10.2026 17:43"
          and ordered[1].strftime(DT_FMT_PY) == "01.11.2026 00:30",
          f"порядок={[str(x) for x in ordered]}")
    # Порог фильтра: в pandas сравнивать можно только «одинаковую» осознанность
    # пояса — tz-aware колонку с tz-aware Timestamp, наивную с наивным.
    tz = view["Создано"].dt.tz
    lo = (pd.Timestamp("2026-10-31", tz=_MSK_TZ) if tz is not None
          else pd.Timestamp("2026-10-31"))
    check("фильтр по дате (маска) работает",
          int((view["Создано"] >= lo).sum()) == 1,
          f"ожидалась 1 строка после 2026-10-31, получено "
          f"{int((view['Создано'] >= lo).sum())}")

    # --- F. Настройка колонки в st.dataframe --------------------------------
    print("\nE. Формат показа в таблице (column_config)")
    cfg = dict(st.column_config.DatetimeColumn(
        "Создано", format=_CREATED_FMT, timezone=_MSK_TZ))
    type_cfg = cfg.get("type_config") or {}
    print(f"  DatetimeColumn: type={type_cfg.get('type')!r}, "
          f"format={type_cfg.get('format')!r}, "
          f"timezone={type_cfg.get('timezone')!r}")
    check("колонка описана как DatetimeColumn",
          type_cfg.get("type") == "datetime", f"type={type_cfg.get('type')!r}")
    check("format = DD.MM.YYYY HH:mm",
          type_cfg.get("format") == "DD.MM.YYYY HH:mm",
          f"format={type_cfg.get('format')!r}")
    check("timezone = Europe/Moscow",
          type_cfg.get("timezone") == _MSK_TZ,
          f"timezone={type_cfg.get('timezone')!r}")

    # --- F. Excel ----------------------------------------------------------
    print("\nF. Выгрузка в Excel")
    ws = openpyxl.load_workbook(io.BytesIO(excel_bytes(view))).active
    headers = [cell.value for cell in ws[1]]
    print(f"  Заголовки файла: {', '.join(headers)}")
    check("заголовки в файле — в порядке ТЗ",
          headers == ORDER_ETALON, f"получено {headers}")

    col = headers.index("Создано") + 1
    cell = ws.cell(row=2, column=col)
    check("дата в файле — дата Excel, а не текст",
          isinstance(cell.value, (datetime, pd.Timestamp)),
          f"значение={cell.value!r}, тип={cell.data_type}")
    check("значение в файле по МСК (17:43)",
          hasattr(cell.value, "strftime")
          and cell.value.strftime(DT_FMT_PY) == "15.10.2026 17:43",
          f"значение={cell.value!r}")
    check("числовой формат ячейки DD.MM.YYYY HH:mm",
          cell.number_format == _CREATED_FMT,
          f"number_format={cell.number_format!r}")
    cell_midnight = ws.cell(row=3, column=col)
    check("переход через сутки в файле (00:30)",
          hasattr(cell_midnight.value, "strftime")
          and cell_midnight.value.strftime(DT_FMT_PY) == "01.11.2026 00:30",
          f"значение={cell_midnight.value!r}")
    check("экспорт не падает на пустой/битой дате",
          ws.cell(row=4, column=col).value in (None, "")
          and ws.cell(row=5, column=col).value in (None, ""),
          f"r4={ws.cell(row=4, column=col).value!r}, "
          f"r5={ws.cell(row=5, column=col).value!r}")
    check("в файле нет ISO-строки вида T…Z",
          not any(
              isinstance(c.value, str) and "T" in c.value and c.value.endswith("Z")
              for row in ws.iter_rows(min_row=2) for c in row
          ),
          "найдена ISO-строка даты")

    # --- Импорт модуля ------------------------------------------------------
    print("\nG. Импорт модуля")
    check("vitro.ui.authors импортируется без ошибок",
          "vitro.ui.authors" in sys.modules)

    # --- Итог ---------------------------------------------------------------
    print("\n" + "=" * 74)
    total = _passed + len(_fails)
    if _fails:
        print(f"ИТОГ: ПРОВАЛ — {len(_fails)} из {total} проверок не прошли:")
        for name in _fails:
            print(f"  · {name}")
        print("=" * 74)
        return 1
    print(f"ИТОГ: OK — {_passed} из {total} проверок прошли.")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
