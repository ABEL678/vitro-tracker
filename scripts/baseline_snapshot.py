#!/usr/bin/env python3
"""
Эталонный снимок цифр «до правок» (веха М0, пункт 0 плана «Волна 1»).

Зачем: после каждой правки волны 1 нужно сравнивать не «на глаз», а diff-ом
двух JSON. Скрипт открывает БД ТОЛЬКО на чтение (file:...?mode=ro, uri=True)
и ничего в неё не пишет.

Куда пишет: data/baseline/2026-12-10/snapshot.json (каталог создаётся).
Если файл уже есть — пишет рядом snapshot_after_<YYYY-MM-DD_HHMM>.json,
перезапись только по флагу --force.

Что внутри (кратко; подробности — в поле notes каждого раздела):
  total_comments / total_documents — count(*) по таблицам;
  statuses — распределение по comments.status (None → "(NULL)", '' → "(пусто)");
  active_total — Новое + Принято в работу + К обсуждению + Не принято;
  plan_kits / plan_drawings — count(*) по таблицам плана выдачи;
  kits_in_documents_outside_plan — различных complex в documents, которых нет в plan_kits;
  db_size_bytes — размер файла БД; sqlite_version — версия библиотеки;
  test_scripts_count — число scripts/test_*.py;
  versioned_cache_* — число декораторов @versioned_cache по вкладкам vitro/ui/*.py;
  workdays_per_year — рабочих дней 2024–2027 по текущему vitro.workdays;
  workdays_per_year_with_transfers — то же по календарю с добавленными переносами;
  due_shift — сколько активных замечаний сдвигают срок (+10 р.д. от created)
              при переходе на календарь с переносами, с разбивкой по величине сдвига.

Запуск:
    .venv\\Scripts\\python.exe scripts\\baseline_snapshot.py
    .venv\\Scripts\\python.exe scripts\\baseline_snapshot.py --force
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vitro import workdays as wd  # noqa: E402  (после правки sys.path)

DEFAULT_DB = ROOT / "data" / "vitro.db"
DEFAULT_OUT = ROOT / "data" / "baseline" / "2026-12-10" / "snapshot.json"

# Активные замечания — набор из vitro/ui/deadlines.py (единый источник истины).
ACTIVE_STATUSES = ("Новое", "Принято в работу", "К обсуждению", "Не принято")
SLA_DAYS = 10

# Переносы, которых сейчас нет в vitro/workdays.py (пункт 1 плана «Волна 1»):
# 09.03.2026 (перенос с вс 08.03), 11.05.2026 (перенос с сб 09.05);
# 2027: 03.05, 10.05, 14.06 — проект постановления, «не подтверждён».
EXTRA_2026 = {(2026, 3, 9), (2026, 5, 11)}
EXTRA_2027 = {(2027, 5, 3), (2027, 5, 10), (2027, 6, 14)}

DECORATOR_RE = re.compile(r"@versioned_cache")


# ---------------------------------------------------------------------------
#  Календарь: текущий и «с переносами»
# ---------------------------------------------------------------------------
def _is_workday_ext(d: date, extra: set[tuple[int, int, int]]) -> bool:
    """:func:`vitro.workdays.is_workday` + дополнительные нерабочие дни."""
    key = (d.year, d.month, d.day)
    if key in extra:
        return False
    return wd.is_workday(d)


def _add_workdays_ext(start: date, n: int, extra: set[tuple[int, int, int]]) -> date:
    """:func:`vitro.workdays.add_workdays` на календаре с переносами."""
    if n <= 0:
        return start
    d = start
    added = 0
    while added < n:
        d += timedelta(days=1)
        if _is_workday_ext(d, extra):
            added += 1
    return d


def workdays_in_year(year: int, extra: set[tuple[int, int, int]]) -> int:
    d = date(year, 1, 1)
    end = date(year, 12, 31)
    n = 0
    while d <= end:
        if _is_workday_ext(d, extra):
            n += 1
        d += timedelta(days=1)
    return n


# ---------------------------------------------------------------------------
#  БД (только чтение)
# ---------------------------------------------------------------------------
def ro_conn(path: Path) -> sqlite3.Connection:
    uri = "file:" + Path(path).as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def table_count(conn: sqlite3.Connection, table: str) -> int:
    """count(*) или -1, если таблицы нет (пустая/не созданная БД не роняет скрипт)."""
    try:
        return int(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
    except sqlite3.Error:
        return -1


def status_distribution(conn: sqlite3.Connection) -> dict[str, int]:
    """
    Распределение по comments.status. NULL → "(NULL)", пустая строка → "(пусто)".
    Пустая/отсутствующая таблица → пустой словарь.
    """
    out: dict[str, int] = {}
    try:
        for row in conn.execute("SELECT status, count(*) AS n FROM comments GROUP BY status"):
            raw = row["status"]
            if raw is None:
                key = "(NULL)"
            elif str(raw).strip() == "":
                key = "(пусто)"
            else:
                key = str(raw)
            out[key] = out.get(key, 0) + int(row["n"])
    except sqlite3.Error:
        return {}
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def active_created_dates(conn: sqlite3.Connection) -> list[date]:
    """Даты created у активных замечаний (None/мусор пропускаются)."""
    placeholders = ",".join("?" * len(ACTIVE_STATUSES))
    try:
        rows = conn.execute(
            f"SELECT created FROM comments WHERE status IN ({placeholders})",
            ACTIVE_STATUSES,
        ).fetchall()
    except sqlite3.Error:
        return []
    out: list[date] = []
    for r in rows:
        d = wd.parse_date(r["created"])
        if d is not None:
            out.append(d)
    return out


def kits_outside_plan(conn: sqlite3.Connection) -> int:
    """
    Различные complex в documents, которых нет в plan_kits.
    Пустые/NULL complex не считаются.
    """
    try:
        q = """
            SELECT count(*) FROM (
                SELECT DISTINCT complex FROM documents
                WHERE complex IS NOT NULL AND TRIM(complex) <> ''
                  AND complex NOT IN (SELECT code FROM plan_kits)
            )
        """
        return int(conn.execute(q).fetchone()[0])
    except sqlite3.Error:
        return -1


# ---------------------------------------------------------------------------
#  Код проекта: тесты и декораторы кэша
# ---------------------------------------------------------------------------
def test_scripts_count() -> int:
    return len(sorted((ROOT / "scripts").glob("test_*.py")))


def versioned_cache_counts() -> tuple[int, dict[str, int]]:
    """Число строк с @versioned_cache по каждому vitro/ui/*.py."""
    per_tab: dict[str, int] = {}
    for p in sorted((ROOT / "vitro" / "ui").glob("*.py")):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        n = sum(1 for line in text.splitlines() if DECORATOR_RE.search(line))
        if n:
            per_tab[p.name] = n
    return sum(per_tab.values()), per_tab


# ---------------------------------------------------------------------------
#  Сдвиг срока
# ---------------------------------------------------------------------------
def due_shift_stats(created: list[date], extra: set[tuple[int, int, int]]) -> dict:
    """
    Считает, у скольких активных замечаний срок (+10 р.д. от created)
    сдвигается при переходе на календарь с переносами, и на сколько дней.
    """
    cache: dict[date, int] = {}
    by_delta: dict[int, int] = {}
    for c in created:
        delta = cache.get(c)
        if delta is None:
            cur = wd.add_workdays(c, SLA_DAYS)
            new = _add_workdays_ext(c, SLA_DAYS, extra)
            delta = (new - cur).days
            cache[c] = delta
        if delta:
            by_delta[delta] = by_delta.get(delta, 0) + 1
    return {
        "active_with_created_date": len(created),
        "shifted_total": sum(by_delta.values()),
        "by_shift_days": {str(k): v for k, v in sorted(by_delta.items())},
    }


# ---------------------------------------------------------------------------
#  Снимок
# ---------------------------------------------------------------------------
def build_snapshot(db_path: Path) -> dict:
    db_path = Path(db_path)
    conn = ro_conn(db_path)
    try:
        sqlite_version = conn.execute("SELECT sqlite_version()").fetchone()[0]
        total_comments = table_count(conn, "comments")
        total_documents = table_count(conn, "documents")
        statuses = status_distribution(conn)
        active_total = sum(statuses.get(s, 0) for s in ACTIVE_STATUSES)
        plan_kits = table_count(conn, "plan_kits")
        plan_drawings = table_count(conn, "plan_drawings")
        kits_outside = kits_outside_plan(conn)
        created = active_created_dates(conn)
    finally:
        conn.close()

    # размер файла: боевая БД + её -wal (копия снимается вместе с WAL)
    size = db_path.stat().st_size if db_path.is_file() else 0
    wal = db_path.with_name(db_path.name + "-wal")
    wal_size = wal.stat().st_size if wal.is_file() else 0

    extra_all = EXTRA_2026 | EXTRA_2027
    vc_total, vc_by_tab = versioned_cache_counts()

    workdays_now = {str(y): workdays_in_year(y, set()) for y in (2024, 2025, 2026, 2027)}
    workdays_ext = {str(y): workdays_in_year(y, extra_all) for y in (2024, 2025, 2026, 2027)}

    shift_2026 = due_shift_stats(created, EXTRA_2026)
    shift_all = due_shift_stats(created, extra_all)

    return {
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "db_path": str(db_path),
            "mode": "read-only (file:...?mode=ro, uri=True) — в БД ничего не пишется",
            "script": "scripts/baseline_snapshot.py",
            "plan": "ПЛАН_ВОЛНА1.md, веха М0 (пункты 0 и 6), эталон из ④.2",
            "notes": (
                "Снимок снимается с боевой БД на чтение. Он же используется как "
                "эталон для сравнения «до/после»: diff двух JSON. Разделы ниже "
                "описывают, что именно считается."
            ),
        },
        "total_comments": total_comments,
        "total_documents": total_documents,
        "statuses": statuses,
        "active_total": active_total,
        "active_statuses": list(ACTIVE_STATUSES),
        "plan_kits": plan_kits,
        "plan_drawings": plan_drawings,
        "kits_in_documents_outside_plan": kits_outside,
        "db_size_bytes": size,
        "db_wal_size_bytes": wal_size,
        "sqlite_version": sqlite_version,
        "test_scripts_count": test_scripts_count(),
        "versioned_cache_total": vc_total,
        "versioned_cache_by_tab": vc_by_tab,
        "workdays_per_year": workdays_now,
        "workdays_per_year_with_transfers": workdays_ext,
        "due_shift": {
            "sla_days": SLA_DAYS,
            "formula": "срок = created + 10 рабочих дней (vitro.workdays.add_workdays)",
            "extra_holidays_2026": sorted(f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in EXTRA_2026),
            "extra_holidays_2027": sorted(f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in EXTRA_2027),
            "variant_2026_only": shift_2026,
            "variant_2026_and_2027": shift_all,
            "expected_from_plan": {"shifted_total": 1361, "by_shift_days": {"1": 1115, "3": 246}},
            "notes": (
                "Берутся только активные замечания (Новое + Принято в работу + "
                "К обсуждению + Не принято) с разбираемой датой created. Для каждой "
                "строки считаются два срока: по текущему календарю vitro.workdays и по "
                "календарю с добавленными переносами; в by_shift_days попадает разница "
                "в календарных днях. variant_2026_only — только переносы 2026 "
                "(09.03 и 11.05), variant_2026_and_2027 — плюс переносы 2027."
            ),
        },
        "notes": {
            "total_comments": "count(*) по таблице comments (все статусы, включая закрытые).",
            "total_documents": "count(*) по таблице documents.",
            "statuses": (
                "GROUP BY comments.status. NULL → \"(NULL)\", пустая строка/пробелы → "
                "\"(пусто)\". Порядок — по убыванию количества."
            ),
            "active_total": (
                "Сумма по status: Новое + Принято в работу + К обсуждению + Не принято "
                "(набор из vitro/ui/deadlines.py, единый источник истины вкладок)."
            ),
            "plan_kits/plan_drawings": "count(*) по таблицам плана выдачи; -1 = таблицы нет.",
            "kits_in_documents_outside_plan": (
                "Число различных documents.complex (непустых), которых нет в plan_kits. "
                "Показывает, сколько комплектов есть в Витро, но не в ведомости плана."
            ),
            "db_size_bytes": "Размер файла БД; db_wal_size_bytes — размер -wal рядом (в копию попадает через VACUUM INTO).",
            "sqlite_version": "SELECT sqlite_version() на соединении к БД.",
            "test_scripts_count": "Число файлов scripts/test_*.py (самодостаточные тесты проекта).",
            "versioned_cache_total": (
                "Число строк с декоратором @versioned_cache в vitro/ui/*.py "
                "(по вкладкам — в versioned_cache_by_tab)."
            ),
            "workdays_per_year": "Число рабочих дней 2024–2027 по текущему vitro.workdays (is_workday по каждому дню года).",
            "workdays_per_year_with_transfers": (
                "То же, но с добавленными переносами: 2026 — 09.03 и 11.05; "
                "2027 — 03.05, 10.05, 14.06 (проект постановления, «не подтверждён»)."
            ),
            "safety": "Скрипт не выполняет INSERT/UPDATE/DELETE, БД открыта через mode=ro.",
        },
    }


def write_snapshot(data: dict, out_path: Path, force: bool) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    target = out_path
    if target.exists() and not force:
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
        target = target.with_name(f"snapshot_after_{stamp}.json")
    with open(target, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=False)
        f.write("\n")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Эталонный снимок цифр БД Vitro-tracker (только чтение).")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="путь к БД")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="путь к JSON")
    parser.add_argument("--force", action="store_true", help="перезаписать существующий JSON")
    parser.add_argument("--quiet", action="store_true", help="не печатать сводку")
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"Ошибка: БД не найдена: {db_path}", file=sys.stderr)
        return 1
    try:
        data = build_snapshot(db_path)
    except sqlite3.Error as exc:
        print(f"Ошибка чтения БД: {exc}", file=sys.stderr)
        return 1
    target = write_snapshot(data, Path(args.out), args.force)

    if not args.quiet:
        print(f"Снимок записан: {target}")
        print(f"  comments={data['total_comments']}, documents={data['total_documents']}, "
              f"активных={data['active_total']}")
        print(f"  statuses={data['statuses']}")
        print(f"  plan_kits={data['plan_kits']}, plan_drawings={data['plan_drawings']}, "
              f"комплектов вне плана={data['kits_in_documents_outside_plan']}")
        print(f"  размер={data['db_size_bytes']} Б, SQLite {data['sqlite_version']}, "
              f"test_*.py={data['test_scripts_count']}, @versioned_cache={data['versioned_cache_total']}")
        print(f"  р.д.: сейчас={data['workdays_per_year']}, "
              f"с переносами={data['workdays_per_year_with_transfers']}")
        v1 = data["due_shift"]["variant_2026_only"]
        v2 = data["due_shift"]["variant_2026_and_2027"]
        print(f"  сдвиг срока (2026): {v1['shifted_total']} {v1['by_shift_days']}; "
              f"(2026+2027): {v2['shifted_total']} {v2['by_shift_days']}")
        exp = data["due_shift"]["expected_from_plan"]
        if v2["shifted_total"] != exp["shifted_total"]:
            print(f"  ВНИМАНИЕ: расхождение с планом (④.2): ожидалось "
                  f"{exp['shifted_total']} {exp['by_shift_days']}, "
                  f"получено {v2['shifted_total']} {v2['by_shift_days']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
