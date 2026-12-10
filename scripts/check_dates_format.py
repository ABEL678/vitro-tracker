#!/usr/bin/env python3
"""
Проверка единого формата дат в таблицах (П8) и порядка колонок «Сроки».

Что проверяется
--------------
A. UTC-путь: ISO-строка из БД (`comments.created`, `comments.fix_date`)
   переводится в МСК и показывается как «ДД.ММ.ГГГГ ЧЧ:ММ»:
     2026-10-15T14:43:15Z → 15.10.2026 17:43
     2026-10-31T21:30:00Z → 01.11.2026 00:30   (переход через сутки)
B. МСК-путь: строки, которые пишет `time_utils.msk_now_str()`
   (`comments.category_date`, `log.timestamp`), УЖЕ московские —
   переводить нельзя, иначе время уедет на +3:
     2026-12-10 12:05:00 → 10.12.2026 12:05   (без сдвига)
     2026-12-10T12:05:00 → 10.12.2026 12:05   (реальный формат БД)
C. Пустое/битое значение и пустой срез не роняют ни один путь.
D. Порядок колонок «Сроки» → «Список замечаний» на синтетическом срезе —
   ровно как в ТЗ владельца, «№ группы» сразу после «ID»:
     Дисциплина, Комплект, Лист, Статус листа, ID, № группы, Замечание,
     Витро, Автор, Статус замечания, Создано, Просрочено (р.д.)
   Без номеров групп колонка «№ группы» не выдумывается (механизм тот же,
   что в authors.py::_order_comment_columns).
E. В таблицах вкладок дата описана как `st.column_config.DatetimeColumn`
   с format="DD.MM.YYYY HH:mm" и timezone="Europe/Moscow" — а не TextColumn.

Запуск:
    .venv\\Scripts\\python.exe scripts\\check_dates_format.py

Итог: 0 — все проверки прошли, 1 — есть провал.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from vitro.time_utils import (  # noqa: E402
    MSK_TZ_NAME,
    TABLE_DISPLAY_FMT,
    TABLE_PY_FMT,
    db_to_msk,
    db_to_msk_text,
)
from vitro.ui.deadlines import (  # noqa: E402
    _LIST_COLUMNS,
    _build_list_table,
)

# Порядок из ТЗ владельца — записан здесь буквально, чтобы проверка не
# подстраивалась под код (если порядок в deadlines.py поменяют — тест упадёт).
ORDER_ETALON = [
    "Дисциплина", "Комплект", "Лист", "Статус листа", "ID", "№ группы",
    "Замечание", "Витро", "Автор", "Статус замечания", "Создано",
    "Просрочено (р.д.)",
]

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


def shown(series) -> list[str]:
    """Как дату увидит пользователь в таблице: МСК + формат ДД.ММ.ГГГГ ЧЧ:ММ."""
    out = []
    for value in db_to_msk(series).tolist():
        out.append("—" if pd.isna(value) else value.strftime(TABLE_PY_FMT))
    return out


def probe_slice(with_groups: bool = True) -> pd.DataFrame:
    """Синтетический срез в том виде, в каком его отдаёт _load_all_categorized."""
    data = {
        "discipline": ["КЖ", "КЖ", "АР"],
        "section": ["Конструкции", "Конструкции", "Архитектура"],
        "complex": ["01-2026-КЖ1-1", "01-2026-КЖ1-1", "01-2026-АР2-3"],
        "sheet": ["Л-01", "Л-02", "Л-10"],
        "_sheet_group": ["B — к сдаче", "B — к сдаче", "C — в работе"],
        "id": [10, 11, 12],
        "comment": ["Замечание 1", "Замечание 2", "Замечание 3"],
        "author": ["Иванов", "Петров", "Иванов"],
        "status": ["Новое", "Принято в работу", "Не принято"],
        "created": [
            "2026-10-15T14:43:15Z",   # → 15.10.2026 17:43
            "2026-10-31T21:30:00Z",   # → 01.11.2026 00:30 (переход через сутки)
            None,                     # пусто — не должно ронять
        ],
        "days_overdue_work": [5, 0, 42],
        "vitro_guid": ["guid-1", "guid-2", "guid-3"],
        "vitro_version": [1, 2, 1],
    }
    if with_groups:
        data["vitro_group_num"] = [1.0, None, 1.5]
    return pd.DataFrame(data)


def config_blocks(path: Path, label: str) -> list[str]:
    """Все блоки column_config для колонки `label` (например DatetimeColumn(…)).

    Одна подпись может встречаться в файле несколько раз («Наш ответ» —
    и в «Ждут заказчика», и в «Листах A»), поэтому возвращаем список:
    проверить нужно каждый блок.
    """
    text = path.read_text(encoding="utf-8")
    blocks = []
    pattern = re.compile(
        r'"' + re.escape(label) + r'"\s*:\s*st\.column_config\.(\w+)\(')
    for match in pattern.finditer(text):
        start = match.end()
        depth = 1
        pos = start
        while pos < len(text) and depth:
            if text[pos] == "(":
                depth += 1
            elif text[pos] == ")":
                depth -= 1
            pos += 1
        blocks.append(match.group(1) + "(" + text[start:pos])
    return blocks


def main() -> int:
    print("=" * 74)
    print("Проверка формата дат в таблицах и порядка колонок «Сроки» (П8)")
    print("=" * 74)

    # --- A. UTC-путь --------------------------------------------------------
    print("\nA. UTC-путь: `created` / `fix_date` (ISO с Z) → МСК")
    got = shown(["2026-10-15T14:43:15Z", "2026-10-31T21:30:00Z"])
    print(f"  2026-10-15T14:43:15Z → {got[0]}")
    print(f"  2026-10-31T21:30:00Z → {got[1]}")
    check("2026-10-15T14:43:15Z → 15.10.2026 17:43",
          got[0] == "15.10.2026 17:43", f"получено {got[0]!r}")
    check("2026-10-31T21:30:00Z → 01.11.2026 00:30 (переход через сутки)",
          got[1] == "01.11.2026 00:30", f"получено {got[1]!r}")

    # --- B. МСК-путь --------------------------------------------------------
    print("\nB. МСК-путь: `category_date` / `log.timestamp` (уже МСК) → без сдвига")
    msk = [value.strftime(TABLE_PY_FMT)
           for value in db_to_msk(["2026-12-10 12:05:00", "2026-12-10T12:05:00"],
                                  already_msk=True).tolist()]
    print(f"  2026-12-10 12:05:00 → {msk[0]}")
    print(f"  2026-12-10T12:05:00 → {msk[1]}  (реальный формат msk_now_str)")
    check("2026-12-10 12:05:00 → 10.12.2026 12:05 (без сдвига на +3)",
          msk[0] == "10.12.2026 12:05", f"получено {msk[0]!r}")
    check("2026-12-10T12:05:00 → 10.12.2026 12:05 (без сдвига на +3)",
          msk[1] == "10.12.2026 12:05", f"получено {msk[1]!r}")
    check("МСК-путь не переводит дату в UTC и обратно",
          msk[0] == msk[1] == "10.12.2026 12:05")

    # --- C. Пустые и битые значения -----------------------------------------
    print("\nC. Пустое/битое значение не роняет ни один путь")
    for label, kwargs in (("UTC-путь", {"already_msk": False}),
                          ("МСК-путь", {"already_msk": True})):
        try:
            res = db_to_msk(["", None, "не дата"], **kwargs)
            text = db_to_msk_text(["", None, "не дата"], **kwargs)
            empty = db_to_msk(pd.Series([], dtype=object), **kwargs)
            ok = (len(res) == 3 and bool(res.isna().all())
                  and text.tolist() == ["", "", ""] and len(empty) == 0)
            check(f"{label}: пусто/мусор → NaT и «», пустой срез → пусто", ok,
                  f"dtype={res.dtype}, text={text.tolist()}")
        except Exception as exc:  # noqa: BLE001 — падение и есть провал
            check(f"{label}: пусто/мусор → NaT и «», пустой срез → пусто",
                  False, f"{type(exc).__name__}: {exc}")

    # --- D. Порядок колонок «Сроки» -----------------------------------------
    print("\nD. Порядок колонок «Сроки» → «Список замечаний»")
    view = _build_list_table(probe_slice(with_groups=True),
                             group_nums={10: 1.0, 12: 1.5})
    order = list(view.columns)
    print(f"  Факт:  {', '.join(order)}")
    print(f"  По ТЗ: {', '.join(ORDER_ETALON)}")
    check("порядок колонок ровно по списку ТЗ", order == ORDER_ETALON,
          f"получено {order}")
    check("«№ группы» сразу после «ID»",
          order.index("№ группы") == order.index("ID") + 1,
          f"ID={order.index('ID')}, № группы={order.index('№ группы')}")
    check("«Просрочено (р.д.)» — последняя колонка",
          order[-1] == "Просрочено (р.д.)", f"получено {order[-1]!r}")
    check("подпись «ID», а не «ИД»",
          "ID" in order and "ИД" not in order, f"колонки={order}")
    check("_LIST_COLUMNS (опорный порядок) совпадает с ТЗ без «№ группы»",
          list(_LIST_COLUMNS) == [c for c in ORDER_ETALON if c != "№ группы"],
          f"_LIST_COLUMNS={list(_LIST_COLUMNS)}")
    check("«№ группы» — числовая (float), пусто → NaN",
          str(view["№ группы"].dtype) == "float64"
          and view["№ группы"].iloc[0] == 1.0
          and pd.isna(view["№ группы"].iloc[1])
          and view["№ группы"].iloc[2] == 1.5,
          f"dtype={view['№ группы'].dtype}, "
          f"значения={view['№ группы'].tolist()}")

    no_groups = _build_list_table(probe_slice(with_groups=False), group_nums={})
    print(f"  Без номеров групп: {', '.join(no_groups.columns)}")
    check("колонки без номеров групп — опорный порядок (без «№ группы»)",
          list(no_groups.columns) == list(_LIST_COLUMNS),
          f"получено {list(no_groups.columns)}")

    dates = [("—" if pd.isna(v) else v.strftime(TABLE_PY_FMT))
             for v in view["Создано"].tolist()]
    print(f"  «Создано»: {dates}")
    check("«Создано» — datetime в МСК (не ISO-текст)",
          str(view["Создано"].dtype) == f"datetime64[us, {MSK_TZ_NAME}]"
          or str(view["Создано"].dtype) == f"datetime64[ns, {MSK_TZ_NAME}]",
          f"dtype={view['Создано'].dtype}")
    check("«Создано»: 15.10.2026 17:43 / 01.11.2026 00:30 / пусто",
          dates == ["15.10.2026 17:43", "01.11.2026 00:30", "—"],
          f"получено {dates}")
    check("сортировка по «Создано» идёт по времени, а не по строке",
          view.sort_values("Создано")["Создано"].tolist()[0].strftime(
              TABLE_PY_FMT) == "15.10.2026 17:43")
    check("«Дисциплина» и «Статус листа» взяты из среза",
          view["Дисциплина"].tolist() == ["КЖ", "КЖ", "АР"]
          and view["Статус листа"].tolist()[:2] == ["B — к сдаче", "B — к сдаче"],
          f"дисциплины={view['Дисциплина'].tolist()}, "
          f"статусы={view['Статус листа'].tolist()}")

    # --- E. Настройки колонок во вкладках -----------------------------------
    print("\nE. В таблицах дата описана как DatetimeColumn (а не TextColumn)")
    check("общий формат — DD.MM.YYYY HH:mm",
          TABLE_DISPLAY_FMT == "DD.MM.YYYY HH:mm", f"{TABLE_DISPLAY_FMT!r}")
    check("общая зона — Europe/Moscow",
          MSK_TZ_NAME == "Europe/Moscow", f"{MSK_TZ_NAME!r}")

    cfg = dict(st.column_config.DatetimeColumn(
        "Создано", format=TABLE_DISPLAY_FMT, timezone=MSK_TZ_NAME))
    type_cfg = cfg.get("type_config") or {}
    check("DatetimeColumn даёт type=datetime, format и timezone",
          type_cfg.get("type") == "datetime"
          and type_cfg.get("format") == "DD.MM.YYYY HH:mm"
          and type_cfg.get("timezone") == "Europe/Moscow",
          f"type_config={type_cfg}")

    # Константы authors.py — те же значения (их импортирует check_authors_table).
    from vitro.ui import authors as _authors  # noqa: PLC0415 — нужен поздний импорт
    check("authors._CREATED_FMT = общий формат DD.MM.YYYY HH:mm",
          _authors._CREATED_FMT == TABLE_DISPLAY_FMT,
          f"{_authors._CREATED_FMT!r}")
    check("authors._MSK_TZ = общая зона Europe/Moscow",
          _authors._MSK_TZ == MSK_TZ_NAME, f"{_authors._MSK_TZ!r}")

    spots = [
        ("vitro/ui/deadlines.py", "Создано", "Создано"),
        ("vitro/ui/authors.py", "fix_date", "Наш ответ"),
        ("vitro/ui/authors.py", "Наш ответ", "Наш ответ"),
        ("vitro/ui/authors.py", "category_date", "Когда"),
        ("vitro/ui/categories.py", "category_date", "Когда"),
        ("vitro/ui/plan.py", "Дата (МСК)", "Дата (МСК)"),
    ]
    for rel, key, label in spots:
        blocks = config_blocks(ROOT / rel, key)
        check(f"{rel}: колонка «{label}» есть в column_config", bool(blocks),
              "блок не найден")
        for block in blocks:
            ok = (block.startswith("DatetimeColumn(")
                  and ("TABLE_DISPLAY_FMT" in block
                       or "_CREATED_FMT" in block)
                  and ("MSK_TZ_NAME" in block or "_MSK_TZ" in block)
                  and label in block)
            first = block.splitlines()[0] if block else "«нет блока»"
            print(f"  {rel} → «{label}»: {first[:60]}…")
            check(f"{rel}: «{label}» — DatetimeColumn + МСК", ok,
                  f"блок={block[:120]!r}")

    print("\n" + "=" * 74)
    total = _passed + len(_fails)
    if _fails:
        print(f"ПРОВАЛ: {len(_fails)} из {total} проверок не прошли")
        for name in _fails:
            print(f"  - {name}")
        return 1
    print(f"ВСЁ ХОРОШО: {_passed} проверок из {total} прошли")
    return 0


if __name__ == "__main__":
    sys.exit(main())
