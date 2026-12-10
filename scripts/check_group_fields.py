#!/usr/bin/env python3
"""
Проверка «№ группы замечаний» сквозь цепочку (П1).

Что проверяет:
A. Ключ группы: group_key("АС2", 1) == "АС2-1",
   group_key("АС2", 1.5) == "АС2-1.5", group_key("АС2", None) == "".
B. Марка комплекта: marka_from_complex("АТ-РД-АС2-С-00") == "АС2";
   мусорный шифр не роняет функцию.
C. Фильтр по группам на синтетическом DataFrame возвращает ожидаемое
   подмножество, включая отдельный пункт «— Без группы —».
D. Миграция идемпотентна: на КОПИИ боевой БД (VACUUM INTO → data/_tmp/)
   init_db() вызывается дважды без ошибок, колонки vitro_group_num /
   vitro_group_id появляются.
E. Путь записи БД: save_all() на копии сохраняет номер и GUID группы.
F. Боевые данные не тронуты: count(*) по comments/documents в
   data/vitro.db до и после теста одинаковы (боевая БД открывается
   только на чтение: file:...?mode=ro).

Запуск:
    .venv\\Scripts\\python.exe scripts\\check_group_fields.py

Итог: 0 — все проверки прошли, 1 — есть провал.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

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


# ---------------------------------------------------------------------------
#  A. Ключ группы
# ---------------------------------------------------------------------------
def check_group_key(groups):
    print("\nA. Составной ключ группы")
    check('group_key("АС2", 1) == "АС2-1"',
          groups.group_key("АС2", 1) == "АС2-1",
          f'получено {groups.group_key("АС2", 1)!r}')
    check('group_key("АС2", 1.5) == "АС2-1.5"',
          groups.group_key("АС2", 1.5) == "АС2-1.5",
          f'получено {groups.group_key("АС2", 1.5)!r}')
    check('group_key("АС2", 2.0) == "АС2-2" (целое без .0)',
          groups.group_key("АС2", 2.0) == "АС2-2",
          f'получено {groups.group_key("АС2", 2.0)!r}')
    check('group_key("АС2", None) == ""',
          groups.group_key("АС2", None) == "",
          f'получено {groups.group_key("АС2", None)!r}')
    check('group_key("АС2", "") == ""',
          groups.group_key("АС2", "") == "",
          f'получено {groups.group_key("АС2", "")!r}')
    check("group_key без марки не собирается (номер не смешивает комплекты)",
          groups.group_key("", 1) == "",
          f'получено {groups.group_key("", 1)!r}')
    print(f"  UNKNOWN_GROUP = {groups.UNKNOWN_GROUP!r}")
    check("UNKNOWN_GROUP — отдельный пункт фильтра",
          groups.UNKNOWN_GROUP == "— Без группы —",
          f'получено {groups.UNKNOWN_GROUP!r}')


# ---------------------------------------------------------------------------
#  B. Марка из шифра комплекта
# ---------------------------------------------------------------------------
def check_marka(groups):
    print("\nB. Марка комплекта из шифра")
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
#  C. Фильтр на синтетическом DataFrame
# ---------------------------------------------------------------------------
def probe_frame():
    import pandas as pd

    return pd.DataFrame({
        "id": [1, 2, 3, 4, 5],
        "complex": [
            "АТ-РД-АС2-С-00",   # группа 1   → АС2-1
            "АТ-РД-АС2-С-00",   # группа 1.5 → АС2-1.5
            "АТ-РД-КЖ1-1-00",   # группа 1   → КЖ1-1 (другой комплект!)
            "АТ-РД-КЖ1-1-00",   # без группы  → ""
            "АТ-РД-АС2-С-00",   # без группы  → ""
        ],
        "vitro_group_num": [1.0, 1.5, 1.0, None, None],
    })


def check_filter(groups):
    print("\nC. Фильтр по группам на синтетическом DataFrame")
    df = probe_frame()
    keyed = groups.add_group_key(df)
    keys = list(keyed["_group_key"])
    etalon = ["АС2-1", "АС2-1.5", "КЖ1-1", "", ""]
    check("ключи по строкам", keys == etalon, f"получено {keys}")

    opts = groups.group_options(df)
    print(f"  варианты фильтра: {opts}")
    check("варианты отсортированы и «Без группы» в конце",
          opts == ["АС2-1", "АС2-1.5", "КЖ1-1", groups.UNKNOWN_GROUP],
          f"получено {opts}")

    sub = groups.filter_by_group_keys(df, ("АС2-1",))
    check("фильтр «АС2-1» → только замечания группы АС2-1 (не КЖ1-1)",
          list(sub["id"]) == [1], f"получено {list(sub['id'])}")

    sub = groups.filter_by_group_keys(df, ("АС2-1", "КЖ1-1"))
    check("фильтр по двум группам → id 1 и 3",
          list(sub["id"]) == [1, 3], f"получено {list(sub['id'])}")

    sub = groups.filter_by_group_keys(df, (groups.UNKNOWN_GROUP,))
    check("фильтр «— Без группы —» → id 4 и 5 (не «0», не «None»)",
          list(sub["id"]) == [4, 5], f"получено {list(sub['id'])}")

    sub = groups.filter_by_group_keys(df, ("АС2-1", groups.UNKNOWN_GROUP))
    check("смешанный выбор → id 1, 4, 5",
          list(sub["id"]) == [1, 4, 5], f"получено {list(sub['id'])}")

    same = groups.filter_by_group_keys(df, ())
    check("пустой выбор → срез не меняется", len(same) == len(df),
          f"получено {len(same)}")

    # Срез без номера группы (как из _load_all_categorized до синка)
    plain = df.drop(columns=["vitro_group_num"])
    check("срез без колонки группы → все в «— Без группы —»",
          groups.group_options(plain) == [groups.UNKNOWN_GROUP],
          f"получено {groups.group_options(plain)}")

    # Номер группы из словаря по ID (путь вкладки «Авторы»)
    nums = {1: 1, 2: 1.5, 3: 1}
    keyed_map = groups.add_group_key(plain, nums=nums)
    check("номера групп из словаря по ID",
          list(keyed_map["_group_key"]) == etalon,
          f"получено {list(keyed_map['_group_key'])}")


# ---------------------------------------------------------------------------
#  D/E. Миграция на копии БД + путь записи
# ---------------------------------------------------------------------------
def check_migration(copy_path: Path):
    import pandas as pd  # noqa: F401 — нужен save_all/get_conn

    from vitro import sqlite_db as db

    print("\nD. Миграция на копии БД (идемпотентность)")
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

    print("\nE. Путь записи: save_all() на копии")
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
    print("Проверка «№ группы замечаний» (П1)")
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
        check_group_key(groups)
        check_marka(groups)
        check_filter(groups)
        check_migration(copy_path)

        print("\nF. Боевые данные не меняются")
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
