#!/usr/bin/env python3
"""
Проверка «№ группы замечаний» (П1b — переделка после замечания владельца).

Владелец: «выделять и сортировать № групп замечаний; каждое замечание имеет
ID и № группы — это два разных идентификатора». Поэтому проверяем НОМЕР
группы (1, 2, 1.5, «— Без группы —»), а не составной ключ «АС2-1».

Что проверяет:
A. Подпись номера группы: group_label(1) == "1", group_label(12.0) == "12",
   group_label(1.5) == "1.5", group_label(None) == "— Без группы —";
   составного ключа (`group_key`) в модуле больше нет.
B. Марка комплекта: marka_from_complex("АТ-РД-АС2-С-00") == "АС2";
   мусорный шифр не роняет функцию (утилита оставлена на будущее).
C. Фильтр по номеру группы на синтетическом DataFrame: выбор возвращает
   ВСЕ замечания этого номера, в том числе на разных комплектах;
   «— Без группы —» — отдельный пункт.
D. Колонка «№ группы» числовая (float + NaN) и сортировка ставит пустые
   группы в конец.
E. Подсветка одинаковых групп: Styler красит строки повторяющихся групп,
   разными цветами соседние группы; пустой срез и срез без групп не падают.
F. Миграция идемпотентна: на КОПИИ боевой БД (VACUUM INTO → data/_tmp/)
   init_db() вызывается дважды без ошибок, колонки vitro_group_num /
   vitro_group_id появляются.
G. Путь записи БД: save_all() на копии сохраняет номер и GUID группы.
H. Боевые данные не тронуты: count(*) по comments/documents в
   data/vitro.db до и после теста одинаковы (боевая БД открывается
   только на чтение: file:...?mode=ro).

Запуск:
    .venv\\Scripts\\python.exe scripts\\check_group_fields.py

Итог: 0 — все проверки прошли, 1 — есть провал.
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LIVE_DB = ROOT / "data" / "vitro.db"
TMP_DIR = ROOT / "data" / "_tmp"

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


def live_counts() -> tuple:
    """count(*) по боевым таблицам; соединение только на чтение."""
    uri = f"file:{LIVE_DB.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=30)
    try:
        comments = conn.execute("SELECT count(*) FROM comments").fetchone()[0]
        documents = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
    finally:
        conn.close()
    return comments, documents


def make_db_copy() -> Path:
    """Копия боевой БД штатным механизмом SQLite (VACUUM INTO)."""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    copy_path = TMP_DIR / f"vitro_group_check_{int(time.time())}.db"
    if copy_path.exists():
        copy_path.unlink()
    uri = f"file:{LIVE_DB.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=60)
    try:
        conn.execute("VACUUM INTO ?", (str(copy_path),))
    finally:
        conn.close()
    return copy_path


def styled_rows(html: str) -> set[int]:
    """Номера строк, которым Styler назначил хоть какой-то CSS."""
    css = html.split("</style>")[0]
    return {int(m) for m in re.findall(r"_row(\d+)_col", css)}


# ---------------------------------------------------------------------------
#  A. Подпись номера группы
# ---------------------------------------------------------------------------
def check_group_label(groups):
    print("\nA. Подпись номера группы (group_label)")
    cases = [
        (1, "1", "целое без хвоста .0"),
        (12.0, "12", "float-целое без хвоста .0"),
        (1.5, "1.5", "дробный номер как есть"),
        ("2", "2", "число строкой"),
        ("1.5", "1.5", "дробное строкой"),
        (None, groups.UNKNOWN_GROUP, "пусто → «— Без группы —»"),
        ("", groups.UNKNOWN_GROUP, "пустая строка → «— Без группы —»"),
        (float("nan"), groups.UNKNOWN_GROUP, "NaN → «— Без группы —»"),
    ]
    for value, etalon, why in cases:
        got = groups.group_label(value)
        check(f"group_label({value!r}) == {etalon!r} ({why})",
              got == etalon, f"получено {got!r}")

    check("UNKNOWN_GROUP == «— Без группы —»",
          groups.UNKNOWN_GROUP == "— Без группы —",
          f"получено {groups.UNKNOWN_GROUP!r}")
    check("UNKNOWN_GROUP проходит через group_label без изменений "
          "(для format_func мультиселекта)",
          groups.group_label(groups.UNKNOWN_GROUP) == groups.UNKNOWN_GROUP,
          f"получено {groups.group_label(groups.UNKNOWN_GROUP)!r}")

    check("составного ключа <марка>-<номер> в UI-пути больше нет "
          "(функции group_key нет в модуле)",
          not hasattr(groups, "group_key"), "group_key всё ещё есть")
    check("group_number(1.5) == 1.5, group_number(None) is None",
          groups.group_number(1.5) == 1.5
          and groups.group_number(None) is None,
          f"{groups.group_number(1.5)!r}, {groups.group_number(None)!r}")


# ---------------------------------------------------------------------------
#  B. Марка из шифра комплекта (утилита на будущее)
# ---------------------------------------------------------------------------
def check_marka(groups):
    print("\nB. Марка комплекта из шифра (утилита, в фильтре не участвует)")
    got = groups.marka_from_complex("АТ-РД-АС2-С-00")
    check('marka_from_complex("АТ-РД-АС2-С-00") == "АС2"',
          got == "АС2", f"получено {got!r}")
    for junk in ("", None, "мусор", "-", "АТ-РД-"):
        try:
            res = groups.marka_from_complex(junk)
            ok = isinstance(res, str)
        except Exception as exc:  # noqa: BLE001
            ok = False
            res = f"{type(exc).__name__}: {exc}"
        check(f"мусорный шифр {junk!r} не роняет: {res!r}", ok)


# ---------------------------------------------------------------------------
#  C. Фильтр по номеру группы
# ---------------------------------------------------------------------------
def probe_frame() -> pd.DataFrame:
    """Срез как из БД: один и тот же номер группы у РАЗНЫХ комплектов."""
    return pd.DataFrame({
        "id": [1, 2, 3, 4, 5],
        "complex": [
            "АТ-РД-АС2-С-00",   # группа 1
            "АТ-РД-АС2-С-00",   # группа 1.5
            "АТ-РД-КЖ1-1-00",   # группа 1 — другой комплект
            "АТ-РД-КЖ1-1-00",   # без группы
            "АТ-РД-АС2-С-00",   # без группы
        ],
        "vitro_group_num": [1.0, 1.5, 1.0, None, None],
    })


def check_filter(groups):
    print("\nC. Фильтр по номеру группы")
    df = probe_frame()

    numbered = groups.add_group_num(df)
    vals = numbered[groups.GROUP_TABLE_COL].tolist()
    print(f"  колонка «{groups.GROUP_TABLE_COL}»: {vals}")
    check("колонка «№ группы» — числа 1.0, 1.5, 1.0, NaN, NaN",
          vals[0] == 1.0 and vals[1] == 1.5 and vals[2] == 1.0
          and pd.isna(vals[3]) and pd.isna(vals[4]), f"получено {vals}")
    check("колонка «№ группы» числовая (float), а не текст",
          pd.api.types.is_float_dtype(numbered[groups.GROUP_TABLE_COL]),
          f"dtype={numbered[groups.GROUP_TABLE_COL].dtype}")

    opts = groups.group_options(df)
    print(f"  варианты фильтра: {opts} → подписи "
          f"{[groups.group_label(o) for o in opts]}")
    check("варианты — реальные номера среза + «— Без группы —» в конце",
          opts == [1.0, 1.5, groups.UNKNOWN_GROUP], f"получено {opts}")
    check("подписи вариантов: «1», «1.5», «— Без группы —»",
          [groups.group_label(o) for o in opts]
          == ["1", "1.5", groups.UNKNOWN_GROUP],
          f"получено {[groups.group_label(o) for o in opts]}")

    sub = groups.filter_by_group(df, (1.0,))
    check("фильтр по номеру 1 → ВСЕ строки номера, включая другой комплект "
          "(id 1 и 3, комплекты не разделяются)",
          list(sub["id"]) == [1, 3], f"получено {list(sub['id'])}")

    sub = groups.filter_by_group(df, (groups.UNKNOWN_GROUP,))
    check("фильтр «— Без группы —» → id 4 и 5 (не «0», не 'None')",
          list(sub["id"]) == [4, 5], f"получено {list(sub['id'])}")

    sub = groups.filter_by_group(df, (1.5, groups.UNKNOWN_GROUP))
    check("смешанный выбор (1.5 + без группы) → id 2, 4, 5",
          list(sub["id"]) == [2, 4, 5], f"получено {list(sub['id'])}")

    same = groups.filter_by_group(df, ())
    check("пустой выбор → срез не меняется", len(same) == len(df),
          f"получено {len(same)}")

    # Срез без номера группы (как из _load_all_categorized до синка)
    plain = df.drop(columns=["vitro_group_num"])
    check("срез без колонки группы → все в «— Без группы —»",
          groups.group_options(plain) == [groups.UNKNOWN_GROUP],
          f"получено {groups.group_options(plain)}")
    check("фильтр «— Без группы —» на срезе без номеров → все строки",
          len(groups.filter_by_group(plain, (groups.UNKNOWN_GROUP,))) == len(df),
          "не совпало")

    # Номер группы из словаря по ID (путь вкладки «Авторы»)
    nums = {1: 1, 2: 1.5, 3: 1}
    numbered_map = groups.add_group_num(plain, nums=nums)
    mvals = numbered_map[groups.GROUP_TABLE_COL].tolist()
    check("номера групп из словаря по ID (1; 1.5; 1; NaN; NaN)",
          mvals[0] == 1.0 and mvals[1] == 1.5 and mvals[2] == 1.0
          and pd.isna(mvals[3]) and pd.isna(mvals[4]), f"получено {mvals}")


# ---------------------------------------------------------------------------
#  D. Числовая колонка и сортировка
# ---------------------------------------------------------------------------
def check_sorting(groups):
    print("\nD. Сортировка по номеру группы (пустые — в конец)")
    df = groups.add_group_num(probe_frame())
    ordered = groups.sort_by_group(df)
    ids = list(ordered["id"])
    print(f"  порядок id после сортировки: {ids}")
    check("сортировка по числу: 1.0 → 1.5 → пустые в конце",
          ids == [1, 3, 2, 4, 5], f"получено {ids}")
    check("сортировка не падает на пустом срезе",
          groups.sort_by_group(df.head(0)).empty, "срез не пустой")
    check("сортировка на срезе без групп не падает",
          len(groups.sort_by_group(df.drop(columns=[groups.GROUP_TABLE_COL])))
          == len(df), "не совпало")


# ---------------------------------------------------------------------------
#  E. Подсветка одинаковых групп
# ---------------------------------------------------------------------------
def check_highlight(groups):
    print("\nE. Подсветка одинаковых групп")
    df = groups.add_group_num(probe_frame())

    highlighted = groups.highlight_groups(df)
    kind = type(highlighted).__name__
    print(f"  тип результата: {kind}")
    check("повторяющаяся группа → Styler (подсветка включена)",
          kind == "Styler", f"получено {kind}")
    rows = styled_rows(highlighted.to_html())
    print(f"  подсвеченные строки (индексы): {sorted(rows)}")
    check("подсвечены строки группы 1 (id 1 и 3, разные комплекты) — "
          "и только они",
          rows == {0, 2}, f"получено {sorted(rows)}")
    check("строка уникальной группы 1.5 и строки без группы не подсвечены",
          rows.isdisjoint({1, 3, 4}), f"получено {sorted(rows)}")

    # Соседние группы различаются цветом
    two = pd.DataFrame({
        "id": [1, 2, 3, 4],
        groups.GROUP_TABLE_COL: [1.0, 1.0, 2.0, 2.0],
    })
    html = groups.highlight_groups(two).to_html()
    colours = groups.GROUP_PALETTE
    print(f"  палитра: {colours[:2]} …")
    check("две разные группы получают разные цвета палитры",
          html.count(colours[0]) > 0 and html.count(colours[1]) > 0
          and colours[0] != colours[1],
          f"вхождений цвета 1: {html.count(colours[0])}, "
          f"цвета 2: {html.count(colours[1])}")

    # Пустой срез и срез без групп не падают
    empty = groups.highlight_groups(df.head(0))
    check("подсветка на пустом срезе не падает",
          isinstance(empty, pd.DataFrame) and empty.empty,
          f"получено {type(empty).__name__}")

    no_groups = groups.add_group_num(probe_frame().drop(columns=["vitro_group_num"]))
    res = groups.highlight_groups(no_groups)
    check("подсветка на срезе без групп не падает и не красит ничего",
          isinstance(res, pd.DataFrame), f"получено {type(res).__name__}")

    check("подсветка без колонки «№ группы» не падает",
          isinstance(groups.highlight_groups(probe_frame()), pd.DataFrame),
          "получено не DataFrame")


# ---------------------------------------------------------------------------
#  F/G. Миграция на копии БД + путь записи
# ---------------------------------------------------------------------------
def check_migration(copy_path: Path):
    from vitro import sqlite_db as db

    print("\nF. Миграция на копии БД (идемпотентность)")
    check("запросы теста идут в копию, а не в боевую БД",
          Path(db.DB_FULL_PATH).resolve() == copy_path.resolve(),
          f"DB_FULL_PATH={db.DB_FULL_PATH}")

    try:
        db.init_db()
        db.init_db()          # повторный запуск не должен падать
        ok = True
        err = ""
    except Exception as exc:  # noqa: BLE001
        ok = False
        err = f"{type(exc).__name__}: {exc}"
    check("init_db() дважды подряд — без ошибок", ok, err)

    with db.get_conn() as conn:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(comments)")}
    check("колонка vitro_group_num есть", "vitro_group_num" in cols)
    check("колонка vitro_group_id есть", "vitro_group_id" in cols)

    with db.get_conn() as conn:
        types = {r["name"]: r["type"] for r in
                 conn.execute("PRAGMA table_info(comments)")}
    print(f"  типы: vitro_group_num={types.get('vitro_group_num')}, "
          f"vitro_group_id={types.get('vitro_group_id')}")
    check("типы колонок REAL и TEXT",
          types.get("vitro_group_num") == "REAL"
          and types.get("vitro_group_id") == "TEXT")

    print("\nG. Путь записи: save_all() на копии")
    docs = [
        {"id": 900001, "leaf": "Л-01", "discipline": "КЖ", "section": "КЖ",
         "complex": "АТ-РД-АС2-С-00", "status": "B", "revision": "0",
         "dir_ref": "", "name": "лист", "status_date": "", "sheet_number": "1",
         "vitro_guid": "guid-1", "vitro_version": 1, "send_date": "",
         "workflow_id": 1},
        {"id": 900002, "leaf": "Л-02", "discipline": "КЖ", "section": "КЖ",
         "complex": "АТ-РД-КЖ1-1-00", "status": "B", "revision": "0",
         "dir_ref": "", "name": "лист", "status_date": "", "sheet_number": "2",
         "vitro_guid": "guid-2", "vitro_version": 1, "send_date": "",
         "workflow_id": 1},
    ]
    comments = [
        # как отдаёт vitro/sync.py после доработки: group_num / group_id
        {"id": 910001, "doc_id": 900001, "comment": "с группой 1",
         "status": "Новое", "author": "Заказчик", "created": "2026-10-01T10:00:00Z",
         "fix_date": None, "group_num": 1, "group_id": "GUID-AS2-1"},
        # как отдаёт fetch_atp_comments (сырые имена SharePoint)
        {"id": 910002, "doc_id": 900001, "comment": "с группой 1.5",
         "status": "Новое", "author": "Заказчик", "created": "2026-10-01T11:00:00Z",
         "fix_date": None,
         "VitroBaseLibraryItemGroupNum": 1.5,
         "VitroBaseLibraryItemGroupId": "GUID-AS2-15"},
        # без группы — должно остаться NULL
        {"id": 910003, "doc_id": 900002, "comment": "без группы",
         "status": "Новое", "author": "Заказчик", "created": "2026-10-01T12:00:00Z",
         "fix_date": None, "group_num": None, "group_id": None},
    ]
    db.save_all(docs, comments, {900001, 900002})

    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT id, vitro_group_num, vitro_group_id FROM comments "
            "ORDER BY id").fetchall()
    got = [(r["id"], r["vitro_group_num"], r["vitro_group_id"]) for r in rows]
    print(f"  в БД: {got}")
    check("save_all сохранил номер группы (1 и 1.5)",
          [r[1] for r in got] == [1, 1.5, None], f"получено {got}")
    check("save_all сохранил GUID группы",
          [r[2] for r in got] == ["GUID-AS2-1", "GUID-AS2-15", None],
          f"получено {got}")
    check("замечание без группы — NULL (не 0 и не 'None')",
          got[2][1] is None and got[2][2] is None, f"получено {got[2]}")


def main() -> int:
    print("Проверка «№ группы замечаний» (П1b)")
    if not LIVE_DB.exists():
        print(f"Нет боевой БД {LIVE_DB} — проверка невозможна")
        return 1

    live_before = live_counts()
    print(f"Боевая БД до теста: comments={live_before[0]:,} "
          f"documents={live_before[1]:,}".replace(",", " "))

    copy_path = make_db_copy()
    print(f"Копия БД: {copy_path}")

    # Все импорты проекта — уже на копию (SQLITE_PATH читается при импорте).
    os.environ["SQLITE_PATH"] = str(copy_path.relative_to(ROOT))

    import vitro.groups as groups  # noqa: E402

    try:
        check_group_label(groups)
        check_marka(groups)
        check_filter(groups)
        check_sorting(groups)
        check_highlight(groups)
        check_migration(copy_path)

        print("\nH. Боевые данные не меняются")
        live_after = live_counts()
        check("count(*) comments до/после теста совпадает",
              live_after[0] == live_before[0],
              f"{live_before[0]} → {live_after[0]}")
        check("count(*) documents до/после теста совпадает",
              live_after[1] == live_before[1],
              f"{live_before[1]} → {live_after[1]}")
    finally:
        if not _fails and copy_path.exists():
            try:
                copy_path.unlink()
            except OSError:
                pass
        else:
            print(f"  (копия оставлена для разбора: {copy_path})")

    print("\n" + "-" * 60)
    if _fails:
        print(f"ПРОВАЛ: {len(_fails)} проверок не прошло")
        for name in _fails:
            print(f"  - {name}")
        return 1
    print(f"ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ: {_passed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
