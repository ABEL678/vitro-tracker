#!/usr/bin/env python3
"""
Тест скрипта резервного копирования (веха М0, пункт 6 плана «Волна 1»).

Проверяет:
A. Копия создаётся, открывается и совпадает по счётчикам с исходной БД.
B. Повторный запуск в тот же день не портит и не дублирует копию (код 2).
C. Ротация удаляет ТОЛЬКО старые файлы шаблона vitro_*.db внутри каталога
   копий и не трогает посторонние файлы (в т. ч. «похожие» по имени).
D. При расхождении счётчиков самопроверки скрипт возвращает 1 и убирает
   битую копию, чтобы следующий запуск мог повториться.
E. Отсутствие файла БД → код 1 (ошибка, а не молчаливый успех).

Тест самодостаточный: сам создаёт временный каталог и тестовую БД,
боевая data/vitro.db не открывается и не изменяется. Работает в
data/_tmp/ (папка в .gitignore): в этом окружении запись в каталоги,
созданные tempfile.mkdtemp, может быть запрещена.

Запуск:
    .venv\\Scripts\\python.exe scripts\\test_backup_rotation.py

Итог: 0 — все проверки прошли, 1 — есть провал.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "backup_db.py"
WORK_ROOT = ROOT / "data" / "_tmp" / "test_backup_rotation"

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


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
#  Подготовка окружения
# ---------------------------------------------------------------------------
def load_backup_module():
    spec = importlib.util.spec_from_file_location("backup_db_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_db(path: Path, comments: int, documents: int) -> None:
    """Тестовая БД с минимальной схемой (comments/documents/log)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE documents (id INTEGER PRIMARY KEY, leaf TEXT);
            CREATE TABLE comments (
                id INTEGER PRIMARY KEY,
                doc_id INTEGER,
                status TEXT,
                created TEXT
            );
            CREATE TABLE log (timestamp TEXT, event TEXT, message TEXT,
                              rows INTEGER, status TEXT);
            """
        )
        conn.executemany("INSERT INTO documents (leaf) VALUES (?)",
                         [(f"doc-{i}",) for i in range(documents)])
        conn.executemany(
            "INSERT INTO comments (doc_id, status, created) VALUES (?, ?, ?)",
            [(1, "Новое", "2026-02-25T10:00:00Z")] * comments,
        )
        conn.commit()
    finally:
        conn.close()


def ro_counts(path: Path) -> tuple[int, int]:
    conn = sqlite3.connect("file:" + path.as_posix() + "?mode=ro", uri=True, timeout=30)
    try:
        return (conn.execute("SELECT count(*) FROM comments").fetchone()[0],
                conn.execute("SELECT count(*) FROM documents").fetchone()[0])
    finally:
        conn.close()


def fresh_dir(name: str) -> Path:
    d = WORK_ROOT / name
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    return d


def copies_in(directory: Path, mod) -> list[Path]:
    """
    Копии «по шаблону» vitro_YYYY-MM-DD_HHMM.db — шаблон берём из самого
    скрипта (mod.name_date), чтобы тест проверял именно его критерий.
    «Похожие» имена вида vitro_archive.db сюда не попадают.
    """
    return sorted(p for p in directory.glob("*.db")
                  if p.is_file() and mod.name_date(p.name) is not None)


# ---------------------------------------------------------------------------
#  A + B. Копия создаётся; повторный запуск не портит и не дублирует
# ---------------------------------------------------------------------------
def test_create_and_repeat(mod) -> None:
    print("A. Копия создаётся и открывается")
    d = fresh_dir("create")
    db = d / "source.db"
    make_db(db, comments=7, documents=3)
    backups = d / "backups"

    rc = mod.main(["--db", str(db), "--dir", str(backups), "--no-app-log", "--quiet"])
    check("код возврата 0", rc == 0, f"получено {rc}")

    found = copies_in(backups, mod)
    check("копия vitro_*.db появилась", len(found) == 1, f"файлов: {len(found)}")
    if found:
        name = found[0].name
        today = date.today().strftime("%Y-%m-%d")
        check("имя содержит сегодняшнюю дату", name.startswith(f"vitro_{today}_"), name)
        try:
            got = ro_counts(found[0])
            opened = True
        except sqlite3.Error as exc:
            opened, got = False, str(exc)
        check("копия открывается read-only", opened, str(got))
        check("счётчики совпадают (comments=7, documents=3)", got == (7, 3), str(got))

    log = backups / "backup.log"
    check("в backup.log есть строка", log.is_file() and "результат=OK" in log.read_text("utf-8"),
          "файла нет или нет записи OK")

    print("B. Повторный запуск в тот же день")
    before = {p.name: (p.stat().st_size, sha256(p)) for p in copies_in(backups, mod)}
    rc2 = mod.main(["--db", str(db), "--dir", str(backups), "--no-app-log", "--quiet"])
    check("код возврата 2 («копия за сегодня уже есть»)", rc2 == 2, f"получено {rc2}")
    after = {p.name: (p.stat().st_size, sha256(p)) for p in copies_in(backups, mod)}
    check("число копий не выросло", len(after) == 1, f"файлов: {len(after)}")
    check("первая копия не испорчена (размер и sha256 те же)", before == after,
          f"было {before}, стало {after}")


# ---------------------------------------------------------------------------
#  C. Ротация
# ---------------------------------------------------------------------------
def test_rotation(mod) -> None:
    print("C. Ротация удаляет только старые vitro_*.db и не трогает посторонние файлы")
    d = fresh_dir("rotation")
    db = d / "source.db"
    make_db(db, comments=2, documents=1)
    backups = d / "backups"
    backups.mkdir(parents=True, exist_ok=True)

    today = date.today()
    old_name = f"vitro_{(today - timedelta(days=40)):%Y-%m-%d}_0600.db"
    mid_name = f"vitro_{(today - timedelta(days=5)):%Y-%m-%d}_0600.db"
    old_file = backups / old_name
    mid_file = backups / mid_name
    for p in (old_file, mid_file):
        p.write_bytes(b"not a real db")
    stranger = backups / "важное_письмо.txt"
    stranger.write_text("не удалять", encoding="utf-8")
    similar = backups / "vitro_archive.db"      # не по шаблону — трогать нельзя
    similar.write_bytes(b"similar name")
    не_наше = backups / "другой_бэкап.db"
    не_наше.write_bytes(b"foreign db")

    rc = mod.main(["--db", str(db), "--dir", str(backups),
                   "--retention-days", "30", "--no-app-log", "--quiet"])
    check("код возврата 0", rc == 0, f"получено {rc}")
    check("старая копия (40 дней) удалена", not old_file.exists())
    check("свежая копия (5 дней) сохранена", mid_file.is_file())
    check("посторонний файл не тронут", stranger.is_file())
    check("похожее имя vitro_archive.db не тронуто", similar.is_file())
    check("чужой *.db не тронут", не_наше.is_file())

    names = [p.name for p in copies_in(backups, mod)]
    check("копий шаблона ровно 2 (сегодня + 5 дней)", len(names) == 2, str(names))

    # ротация не должна уносить копию за сегодня даже при --retention-days 0
    rc2 = mod.main(["--db", str(db), "--dir", str(backups),
                    "--retention-days", "0", "--no-app-log", "--quiet"])
    check("при --retention-days 0 код 2 и копия на месте",
          rc2 == 2 and len(copies_in(backups, mod)) == 2, f"код {rc2}, файлов {len(copies_in(backups, mod))}")


# ---------------------------------------------------------------------------
#  D. Расхождение счётчиков → код 1
# ---------------------------------------------------------------------------
def test_mismatch(mod) -> None:
    print("D. Расхождение счётчиков → скрипт возвращает ошибку")
    d = fresh_dir("mismatch")
    db = d / "source.db"
    make_db(db, comments=5, documents=2)
    backups = d / "backups"

    os.environ["BACKUP_TEST_MISMATCH"] = "1"
    try:
        rc = mod.main(["--db", str(db), "--dir", str(backups), "--no-app-log", "--quiet"])
    finally:
        os.environ.pop("BACKUP_TEST_MISMATCH", None)
    check("код возврата 1", rc == 1, f"получено {rc}")
    check("битая копия не оставлена", len(copies_in(backups, mod)) == 0,
          f"файлов: {len(copies_in(backups, mod))}")
    log = backups / "backup.log"
    text = log.read_text("utf-8") if log.is_file() else ""
    check("в журнале записана ошибка самопроверки",
          "ОШИБКА САМОПРОВЕРКИ" in text and "comments" in text, text.strip()[:200])

    # после снятия хука скрипт снова работает: ошибка не «залипает»
    rc2 = mod.main(["--db", str(db), "--dir", str(backups), "--no-app-log", "--quiet"])
    check("повторный запуск после ошибки — код 0", rc2 == 0, f"получено {rc2}")


# ---------------------------------------------------------------------------
#  E. Нет файла БД → код 1
# ---------------------------------------------------------------------------
def test_missing_db(mod) -> None:
    print("E. Отсутствующая БД")
    d = fresh_dir("missing")
    rc = mod.main(["--db", str(d / "нет_такой.db"), "--dir", str(d / "backups"),
                   "--no-app-log", "--quiet"])
    check("код возврата 1", rc == 1, f"получено {rc}")


# ---------------------------------------------------------------------------
def main() -> int:
    print("=" * 70)
    print("Тест: scripts/backup_db.py — копия, повторный запуск, ротация")
    print("=" * 70)
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    mod = load_backup_module()

    test_create_and_repeat(mod)
    test_rotation(mod)
    test_mismatch(mod)
    test_missing_db(mod)

    print("-" * 70)
    total = _passed + len(_fails)
    if _fails:
        print(f"ИТОГ: ПРОВАЛ — {len(_fails)} из {total} проверок: {', '.join(_fails)}")
        return 1
    print(f"ИТОГ: OK — {total} проверок прошло")
    return 0


if __name__ == "__main__":
    sys.exit(main())
