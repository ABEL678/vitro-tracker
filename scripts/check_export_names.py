#!/usr/bin/env python3
"""
Проверка единого имени файла выгрузок — `vitro/ui/_utils.py` → `export_filename`.

Проверяет:
  1. префикс проекта (`PROJECT_CODE`_`PROJECT_NAME_SHORT`) присутствует;
  2. `PROJECT_NAME_SHORT` из `.env` приоритетнее `PROJECT_NAME`;
  3. фолбэк без `PROJECT_NAME_SHORT` — первые 40 символов `PROJECT_NAME`
     по границе слова (последнее неполное слово отбрасывается);
  4. запрещённые в Windows символы заменяются на «_»;
  5. короткое название объекта — не длиннее 40 символов;
  6. имя файла целиком — не длиннее 120 символов;
  7. пустые `PROJECT_CODE` / `PROJECT_NAME` дают прежнее имя без префикса;
  8. дата-штамп в формате ГГГГММДД_ЧЧММ;
  9. все реальные кнопки выгрузок (Авторы, Экспорт, План, Сводка) — ≤ 120;
 10. пример итогового имени (время зафиксировано: 10.12.2026 11:30).

Запуск:
    .venv\\Scripts\\python.exe scripts\\check_export_names.py

Код возврата: 0 — все проверки прошли, 1 — есть ошибки.
"""

import re
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import vitro.ui._utils as utl                       # noqa: E402
from vitro import config                            # noqa: E402
from vitro.ui._utils import export_filename         # noqa: E402

FAILED = []

# Зафиксированное «сейчас» — чтобы проверки были воспроизводимыми.
FIXED = datetime(2026, 12, 10, 11, 30)
STAMP_RE = re.compile(r"_(\d{8})_(\d{4})\.[A-Za-z0-9]+$")
BAD_CHARS = '\\/:*?"<>|'


class _FixedDatetime(datetime):
    """datetime.now() → FIXED (только для проверки)."""

    @classmethod
    def now(cls, tz=None):
        return FIXED


def check(title: str, ok: bool, detail: str = "") -> None:
    print(f"[{'OK  ' if ok else 'FAIL'}] {title}"
          + (f"\n         {detail}" if detail else ""))
    if not ok:
        FAILED.append(title)


def _patched(code, name, short=""):
    """Контекст: подменить PROJECT_CODE / PROJECT_NAME / PROJECT_NAME_SHORT
    и «сейчас». `short` по умолчанию пуст — чтобы проверки фолбэка не
    зависели от того, что лежит в реальном `.env`."""
    stack = [patch.object(utl._config, "PROJECT_CODE", code),
             patch.object(utl._config, "PROJECT_NAME", name),
             patch.object(utl._config, "PROJECT_NAME_SHORT", short),
             patch.object(utl, "datetime", _FixedDatetime)]
    return stack


def make(code, name, what='Отчет по замечаниям КЖ', ext="xlsx",
         stamp=True, short=""):
    """Имя файла при заданных PROJECT_* и фиксированном времени."""
    stack = _patched(code, name, short)
    for ctx in stack:
        ctx.start()
    try:
        return export_filename(what, ext, stamp=stamp)
    finally:
        for ctx in reversed(stack):
            ctx.stop()


def obj_part(filename: str, code: str, desc: str = '') -> str:
    """Вытащить из имени файла часть «название объекта»."""
    body = filename[len(code) + 1:] if code and filename.startswith(code) else filename
    if desc:
        return body.split(f"_{desc}")[0]
    return body


def main() -> int:
    print("=== Имя файла выгрузки (export_filename) ===")

    # --- 1. Префикс проекта (реальный .env) ---
    real = export_filename("Отчет по замечаниям КЖ")
    if config.PROJECT_CODE and config.PROJECT_NAME:
        check("префикс из .env присутствует",
              real.startswith(f"{config.PROJECT_CODE}_"),
              real)
    else:
        check(".env: PROJECT_CODE/PROJECT_NAME заданы", False,
              "переменных нет — на сервере нужен новый .env "
              "(см. AGENTS.md); имена будут без префикса")

    if getattr(config, "PROJECT_NAME_SHORT", ""):
        check("PROJECT_NAME_SHORT из .env попадает в имя",
              f"_{config.PROJECT_NAME_SHORT}_" in real, real)
    else:
        print("[INFO] PROJECT_NAME_SHORT не задан — работает фолбэк по "
              "PROJECT_NAME (не ошибка: старый .env на сервере)")

    # --- 2. Приоритет PROJECT_NAME_SHORT ---
    long_name = ("Общественно-деловой центр, расположенный по адресу: "
                 "г. Санкт-Петербург, Красногвардейский район")
    short_res = make("20139", long_name, short="ОДЦ_Красногвардейская площадь")
    check("PROJECT_NAME_SHORT приоритетнее PROJECT_NAME",
          short_res == ("20139_ОДЦ_Красногвардейская площадь_"
                        "Отчет по замечаниям КЖ_20261210_1130.xlsx"),
          short_res)

    # --- 3. Фолбэк: первые 40 символов PROJECT_NAME по границе слова ---
    fallback = make("20139", long_name)
    fb_obj = obj_part(fallback, "20139", "Отчет по замечаниям КЖ")
    check("без PROJECT_NAME_SHORT — обрезка PROJECT_NAME по границе слова",
          fb_obj == "Общественно-деловой центр", f"часть объекта: {fb_obj!r}")
    check("фолбэк не длиннее 40 символов",
          len(fb_obj) <= utl.PROJECT_NAME_SHORT_MAX_LEN == 40,
          f"длина части объекта: {len(fb_obj)}")
    one_word = obj_part(make("20139", "Я" * 150), "20139",
                        "Отчет по замечаниям КЖ")
    check("слово без пробелов обрезается до 40 символов",
          len(one_word) == 40, f"длина: {len(one_word)}")

    # --- 4. Запрещённые символы ---
    dirty = make("2013:9", "Объект/Тест*1?", what='Сводка: "КЖ"/КМ*')
    check("запрещённые символы заменены на «_»",
          not any(ch in dirty for ch in BAD_CHARS), dirty)
    dirty_short = make("20139", "Объект", short='ОДЦ/Крас:но*в?')
    check("запрещённые символы в PROJECT_NAME_SHORT тоже заменены",
          not any(ch in dirty_short for ch in BAD_CHARS), dirty_short)
    check("перевод строки в описании → пробел",
          "\n" not in make("20139", "Объект", what="Строка1\nСтрока2")
          and "  " not in make("20139", "Объект", what="Строка1\nСтрока2"),
          make("20139", "Объект", what="Строка1\nСтрока2"))

    # --- 5. Общая длина имени ≤ 120 ---
    huge = make("20139", "Я" * 500,
                what="Очень длинное описание выгрузки " * 10)
    check("имя файла не длиннее 120 символов",
          len(huge) <= 120 and utl.EXPORT_FILENAME_MAX_LEN == 120,
          f"{len(huge)} символов: {huge}")
    check("имя с реальным названием объекта ≤ 120 символов",
          len(real) <= 120, f"{len(real)} символов: {real}")
    check("реальное имя совпадает с ожидаемым видом",
          real.startswith(f"{config.PROJECT_CODE}_"
                          f"{utl.project_name_short()}_Отчет по замечаниям КЖ_"),
          real)

    # --- 6. Фолбэк без переменных (старый .env на сервере) ---
    plain = make("", "", what="Отчет по замечаниям КЖ")
    check("пустые PROJECT_* → прежний вид без префикса",
          plain == "Отчет по замечаниям КЖ_20261210_1130.xlsx", plain)
    with patch.object(utl._config, "PROJECT_CODE", ""), \
            patch.object(utl._config, "PROJECT_NAME", ""), \
            patch.object(utl._config, "PROJECT_NAME_SHORT", ""):
        empty_real = export_filename("Сводный план", "pdf")
    check("фолбэк работает и в реальном вызове (без патча времени)",
          empty_real.startswith("Сводный план_")
          and empty_real.endswith(".pdf")
          and "20139" not in empty_real, empty_real)

    # --- 7. Дата ГГГГММДД_ЧЧММ ---
    m = STAMP_RE.search(make("20139", "Объект"))
    check("дата-штамп в формате ГГГГММДД_ЧЧММ",
          bool(m) and m.group(1) == "20261210" and m.group(2) == "1130",
          m.group(0) if m else "шаблон не найден")
    check("stamp=False — без даты",
          make("20139", "Объект", what="Статусы комплектов", stamp=False)
          == "20139_Объект_Статусы комплектов.xlsx",
          make("20139", "Объект", what="Статусы комплектов", stamp=False))
    check("расширение подставляется без точки",
          make("20139", "Объект", ext=".PDF").endswith(".pdf"),
          make("20139", "Объект", ext=".PDF"))

    # --- 8. Все реальные кнопки выгрузок ≤ 120 символов ---
    # Значения `what` — как в коде: authors.py (4), plan.py (2),
    # summary.py (1), export.py (два самых длинных реальных случая).
    buttons = [
        ("authors.py: все замечания", "Все замечания", "xlsx"),
        ("authors.py: готовы к переводу в A", "Готовы к переводу в A", "xlsx"),
        ("authors.py: листы A и аннул.", "Листы A и аннулированные", "xlsx"),
        ("authors.py: закрытые замечания", "Закрытые замечания", "xlsx"),
        ("plan.py: сводный план", "Сводный план", "xlsx"),
        ("plan.py: план выдачи, листы", "План выдачи, листы", "xlsx"),
        ("summary.py: разрез", "Разрез: Дисциплина и статус замечания", "xlsx"),
        ("export.py: PDF на 68 217 строк", "SVG_Конструктивные решения КЖ1", "pdf"),
        ("export.py: статусы комплектов",
         "Сводный план выдачи комплектов на 10.12.2026 статусы", "xlsx"),
    ]
    print("\n=== Длины имён по всем кнопкам выгрузок (лимит 120) ===")
    over = []
    for label, what, ext in buttons:
        name = export_filename(what, ext)
        ok = len(name) <= utl.EXPORT_FILENAME_MAX_LEN
        if not ok:
            over.append(name)
        print(f"  {'OK  ' if ok else 'FAIL'} {len(name):3d}  {label}: {name}")
    check("все кнопки выгрузок дают имя ≤ 120 символов",
          not over, "; ".join(over) if over else "")

    # --- 9. Пример для отчёта ---
    example = make(config.PROJECT_CODE or "20139",
                   config.PROJECT_NAME or "Общественно-деловой центр",
                   what="Отчет по замечаниям КЖ",
                   short=getattr(config, "PROJECT_NAME_SHORT", ""))
    print("\n=== Пример имени (время 10.12.2026 11:30) ===")
    print(example)
    print(f"длина: {len(example)} символов (лимит 120)")
    check("пример ≤ 120 символов", len(example) <= 120, example)

    print()
    if FAILED:
        print(f"ПРОВАЛЕНО проверок: {len(FAILED)}")
        for t in FAILED:
            print(f"  - {t}")
        return 1
    print("Все проверки пройдены.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
