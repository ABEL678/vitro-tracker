#!/usr/bin/env python3
"""
Резервная копия БД Vitro-tracker (веха М0, пункт 6 плана «Волна 1»).

Почему нельзя копировать файл «руками»: в каталоге data/ рядом с vitro.db
лежат vitro.db-wal и vitro.db-shm. Copy-Item в такой ситуации даёт копию
без свежих записей из WAL. Поэтому копия снимается ТОЛЬКО штатным
механизмом SQLite — VACUUM INTO из соединения, открытого на чтение.

Что делает скрипт:
  1. Открывает боевую БД ТОЛЬКО на чтение (file:...?mode=ro, uri=True).
  2. Снимает копию в data/backups/vitro_YYYY-MM-DD_HHMM.db
     (каталог создаётся; существующий файл никогда не перезаписывается).
     Если копия за сегодня уже есть — выходит с кодом 2 и ничего не трогает
     («повторный запуск не портит первую»).
  3. Самопроверка: открывает копию на чтение и сверяет count(*) по comments
     и documents с боевой БД. Расхождение → код 1, битая копия удаляется
     (чтобы следующий запуск мог повторить попытку), сообщение в журнал.
  4. Ротация: удаляет ТОЛЬКО файлы шаблона vitro_YYYY-MM-DD_HHMM.db старше
     --retention-days дней внутри --dir. Никаких рекурсивных удалений,
     посторонние файлы в каталоге не трогаются.
  5. Журнал: строка в <dir>/backup.log + запись в таблицу log через
     vitro.sqlite_db.log_event (если модуль импортируется и журнал не отключён).

Коды возврата: 0 — успех, 1 — ошибка, 2 — копия за сегодня уже есть.

Запуск:
    .venv\\Scripts\\python.exe scripts\\backup_db.py
    .venv\\Scripts\\python.exe scripts\\backup_db.py --db data/vitro.db --dir data/backups --retention-days 30 --quiet

Тестовый хук (используется только scripts/test_backup_rotation.py):
    переменная окружения BACKUP_TEST_MISMATCH=1 заставляет самопроверку
    сравнивать с завышенным числом строк comments — так проверяется ветка
    «расхождение → код 1» без порчи настоящей копии.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Шаблон имени копии: только такие файлы скрипт считает «своими»
# и только их удаляет при ротации.
NAME_RE = re.compile(r"^vitro_(\d{4})-(\d{2})-(\d{2})_(\d{4})\.db$")

DEFAULT_DB = ROOT / "data" / "vitro.db"
DEFAULT_DIR = ROOT / "data" / "backups"
DEFAULT_RETENTION_DAYS = 30
TABLES_TO_VERIFY = ("comments", "documents")


# ---------------------------------------------------------------------------
#  Вспомогательное
# ---------------------------------------------------------------------------
def ro_conn(path: Path) -> sqlite3.Connection:
    """Соединение к БД строго на чтение (ничего не пишет, WAL не трогает)."""
    uri = "file:" + path.as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def counts(conn: sqlite3.Connection, tables=TABLES_TO_VERIFY) -> dict[str, int]:
    """count(*) по перечисленным таблицам; отсутствующая таблица → -1."""
    out: dict[str, int] = {}
    for t in tables:
        try:
            out[t] = int(conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0])
        except sqlite3.Error:
            out[t] = -1
    return out


def copy_name(now: datetime | None = None) -> str:
    now = now or datetime.now()
    return f"vitro_{now:%Y-%m-%d_%H%M}.db"


def name_date(name: str) -> date | None:
    """Дата из имени копии; None, если имя не по шаблону."""
    m = NAME_RE.match(name)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def today_copies(directory: Path, today: date | None = None) -> list[Path]:
    """Копии за указанный день (по дате в имени), только файлы шаблона."""
    today = today or date.today()
    found = []
    for p in directory.glob("*.db"):
        if not p.is_file():
            continue
        if name_date(p.name) == today:
            found.append(p)
    return sorted(found)


# ---------------------------------------------------------------------------
#  Ротация
# ---------------------------------------------------------------------------
def rotate(directory: Path, retention_days: int, today: date | None = None,
           quiet: bool = False) -> tuple[list[str], list[str]]:
    """
    Удаляет копии старше retention_days дней.

    Возвращает (удалённые, пропущенные). Удаляются ТОЛЬКО файлы, чьё имя
    целиком совпадает с шаблоном vitro_YYYY-MM-DD_HHMM.db и которые лежат
    непосредственно в directory. Посторонние файлы не трогаются никогда.
    """
    today = today or date.today()
    removed: list[str] = []
    skipped: list[str] = []
    if retention_days < 0:
        return removed, skipped
    if not directory.is_dir():
        return removed, skipped

    for p in sorted(directory.glob("*.db")):
        d = name_date(p.name)
        if d is None:
            skipped.append(p.name)          # не наш шаблон — не трогаем
            continue
        if not p.is_file():
            skipped.append(p.name)          # каталог/симлинк — не трогаем
            continue
        age = (today - d).days
        if age > retention_days:
            # защита от выхода за пределы каталога копий
            if p.resolve().parent != directory.resolve():
                skipped.append(p.name)
                continue
            try:
                p.unlink()
                removed.append(p.name)
                if not quiet:
                    print(f"Ротация: удалена старая копия {p.name} (возраст {age} дн.)")
            except OSError as exc:
                skipped.append(p.name)
                print(f"Ротация: не удалось удалить {p.name}: {exc}", file=sys.stderr)
    return removed, skipped


# ---------------------------------------------------------------------------
#  Журналы
# ---------------------------------------------------------------------------
def log_line(directory: Path, text: str) -> None:
    """Строка в <dir>/backup.log (UTF-8 без BOM, LF)."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with open(directory / "backup.log", "a", encoding="utf-8", newline="\n") as f:
            f.write(text.rstrip("\n") + "\n")
    except OSError as exc:
        print(f"Журнал backup.log недоступен: {exc}", file=sys.stderr)


def app_log(db_path: Path, event: str, message: str, rows: int, status: str,
            enabled: bool = True) -> None:
    """
    Запись в таблицу log штатной функцией проекта log_event().
    Импорт отдельный и «мягкий»: если vitro.sqlite_db недоступен
    (нет зависимостей, БД занята и т. п.) — это не ошибка бэкапа.
    """
    if not enabled:
        return
    try:
        sys.path.insert(0, str(ROOT))
        # log_event пишет в БД по пути из SQLITE_PATH — направляем на ту же
        # базу, для которой снималась копия, чтобы журнал не уехал в другую.
        os.environ["SQLITE_PATH"] = str(db_path)
        from vitro.sqlite_db import log_event  # noqa: WPS433 (мягкий импорт)
        log_event(event, message, rows, status)
    except Exception as exc:  # noqa: BLE001 — журнал не должен ронять бэкап
        print(f"Предупреждение: запись в таблицу log не выполнена ({exc})",
              file=sys.stderr)


# ---------------------------------------------------------------------------
#  Самопроверка
# ---------------------------------------------------------------------------
def check_copy(copy_path: Path, expected: dict[str, int]) -> list[str]:
    """
    Сверяет копию с ожидаемыми числами. Возвращает список расхождений
    (пустой список — всё сошлось). Копия открывается только на чтение.
    """
    problems: list[str] = []
    try:
        conn = ro_conn(copy_path)
    except sqlite3.Error as exc:
        return [f"копия не открывается: {exc}"]
    try:
        try:
            actual = counts(conn, tuple(expected))
        except sqlite3.Error as exc:
            return [f"не удалось посчитать строки в копии: {exc}"]
        try:
            integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
        except sqlite3.Error:
            integrity = "ok"
        if str(integrity).lower() not in ("ok",):
            problems.append(f"PRAGMA quick_check вернул: {integrity}")
    finally:
        conn.close()

    for table, want in expected.items():
        got = actual.get(table, -1)
        if got != want:
            problems.append(f"{table}: в копии {got}, в боевой БД {want}")
    return problems


# ---------------------------------------------------------------------------
#  Основная работа
# ---------------------------------------------------------------------------
def make_backup(db_path: Path, directory: Path, retention_days: int,
                quiet: bool = False, use_app_log: bool = True) -> int:
    db_path = Path(db_path)
    directory = Path(directory)
    say = (lambda *a, **k: None) if quiet else print

    if not db_path.is_file():
        msg = f"Боевая БД не найдена: {db_path}"
        print("Ошибка: " + msg, file=sys.stderr)
        log_line(directory, f"{datetime.now():%Y-%m-%d %H:%M:%S} | результат=ОШИБКА | {msg}")
        return 1

    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()

    exist = today_copies(directory, stamp.date())
    if exist:
        msg = (f"Копия за сегодня уже есть: {exist[0].name} "
               f"({exist[0].stat().st_size} Б). Повторный запуск не выполняется.")
        say(msg)
        log_line(directory,
                 f"{stamp:%Y-%m-%d %H:%M:%S} | размер={exist[0].stat().st_size} | "
                 f"файл={exist[0].name} | результат=ПРОПУСК (копия за сегодня есть) | "
                 f"comments=- documents=-")
        return 2

    target = directory / copy_name(stamp)
    if target.exists():                     # теоретически возможно в ту же минуту
        print(f"Ошибка: файл уже существует, перезапись запрещена: {target}",
              file=sys.stderr)
        log_line(directory, f"{stamp:%Y-%m-%d %H:%M:%S} | результат=ОШИБКА | "
                            f"файл={target.name} уже существует")
        return 1

    say(f"Копирую {db_path} → {target} (VACUUM INTO)…")
    try:
        src = ro_conn(db_path)
        try:
            expected = counts(src)
            # VACUUM INTO — консистентный снимок штатным механизмом SQLite,
            # учитывает содержимое -wal. Целевой файл должен отсутствовать.
            src.execute("VACUUM INTO ?", (str(target),))
        finally:
            src.close()
    except sqlite3.Error as exc:
        print(f"Ошибка копирования: {exc}", file=sys.stderr)
        log_line(directory, f"{stamp:%Y-%m-%d %H:%M:%S} | результат=ОШИБКА | "
                            f"файл={target.name} | копирование не удалось: {exc}")
        return 1

    if os.environ.get("BACKUP_TEST_MISMATCH") == "1":
        # только для scripts/test_backup_rotation.py
        expected = dict(expected)
        expected["comments"] = expected.get("comments", 0) + 1

    size = target.stat().st_size
    problems = check_copy(target, expected)
    rows_txt = ", ".join(f"{k}={v}" for k, v in expected.items())

    if problems:
        detail = "; ".join(problems)
        print(f"Ошибка самопроверки копии: {detail}", file=sys.stderr)
        # битую копию убираем, чтобы следующий запуск сегодня мог повторить
        try:
            target.unlink()
            detail += " (битая копия удалена)"
        except OSError as exc:
            detail += f" (битую копию удалить не удалось: {exc})"
        log_line(directory, f"{stamp:%Y-%m-%d %H:%M:%S} | размер={size} | "
                            f"файл={target.name} | результат=ОШИБКА САМОПРОВЕРКИ | "
                            f"{rows_txt} | {detail}")
        app_log(db_path, "backup_error", detail, 0, "ОШИБКА",
                enabled=use_app_log and not quiet)
        return 1

    removed, skipped = rotate(directory, retention_days, stamp.date(), quiet=quiet)

    say(f"Готово: {target.name}, {size} Б; в копии {rows_txt}.")
    if removed:
        say(f"Ротация удалила {len(removed)} файл(ов): " + ", ".join(removed))
    if skipped:
        say("Ротация не трогала: " + ", ".join(skipped))

    log_line(directory, f"{stamp:%Y-%m-%d %H:%M:%S} | размер={size} | "
                        f"файл={target.name} | результат=OK | {rows_txt} | "
                        f"ротация удалила={len(removed)}")
    total = sum(v for v in expected.values() if v > 0)
    app_log(db_path, "backup", f"{target.name}, {size} Б, ротация удалила "
                               f"{len(removed)}", total, "OK",
            enabled=use_app_log and not quiet)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Консистентная резервная копия БД Vitro-tracker (VACUUM INTO).")
    parser.add_argument("--db", default=str(DEFAULT_DB),
                        help="путь к боевой БД (по умолчанию data/vitro.db)")
    parser.add_argument("--dir", default=str(DEFAULT_DIR),
                        help="каталог копий (по умолчанию data/backups)")
    parser.add_argument("--retention-days", type=int, default=DEFAULT_RETENTION_DAYS,
                        help="сколько дней хранить копии (по умолчанию 30)")
    parser.add_argument("--quiet", action="store_true",
                        help="не печатать прогресс (ошибки — всегда)")
    parser.add_argument("--no-app-log", action="store_true",
                        help="не писать в таблицу log (служебный ключ для тестов)")
    args = parser.parse_args(argv)

    if args.retention_days < 0:
        print("Ошибка: --retention-days не может быть отрицательным",
              file=sys.stderr)
        return 1
    return make_backup(Path(args.db), Path(args.dir), args.retention_days,
                       quiet=args.quiet, use_app_log=not args.no_app_log)


if __name__ == "__main__":
    sys.exit(main())
