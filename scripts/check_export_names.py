#!/usr/bin/env python3
"""
Проверка единого имени файла выгрузок — `vitro/ui/_utils.py` → `export_filename`.

Проверяет:
  1. префикс проекта (`PROJECT_CODE`_`PROJECT_NAME`) присутствует;
  2. запрещённые в Windows символы заменяются на «_»;
  3. название объекта обрезается до 100 символов;
  4. имя файла целиком — не длиннее 200 символов;
  5. пустые `PROJECT_CODE` / `PROJECT_NAME` дают прежнее имя без префикса;
  6. дата-штамп в формате ГГГГММДД_ЧЧММ;
  7. пример итогового имени (время зафиксировано: 10.12.2026 11:30).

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


def _patched(code, name):
    """Контекст: подменить PROJECT_CODE / PROJECT_NAME и «сейчас»."""
    stack = [patch.object(utl._config, "PROJECT_CODE", code),
             patch.object(utl._config, "PROJECT_NAME", name),
             patch.object(utl, "datetime", _FixedDatetime)]
    return stack


def make(code, name, what='Отчет по замечаниям КЖ', ext="xlsx",
         stamp=True):
    """Имя файла при заданных PROJECT_CODE/PROJECT_NAME и фиксированном времени."""
    stack = _patched(code, name)
    for ctx in stack:
        ctx.start()
    try:
        return export_filename(what, ext, stamp=stamp)
    finally:
        for ctx in reversed(stack):
            ctx.stop()


def main() -> int:
    print("=== Имя файла выгрузки (export_filename) ===")

    # --- 1. Префикс проекта ---
    real = export_filename("Отчет по замечаниям КЖ")
    if config.PROJECT_CODE and config.PROJECT_NAME:
        check("префикс из .env присутствует",
              real.startswith(f"{config.PROJECT_CODE}_"),
              real)
    else:
        check(".env: PROJECT_CODE/PROJECT_NAME заданы", False,
              "переменных нет — на сервере нужен новый .env "
              "(см. AGENTS.md); имена будут без префикса")

    name = make("20139", "Общественно-деловой центр")
    check("префикс «код_объект» в имени",
          name.startswith("20139_Общественно-деловой центр_"), name)
    check("описание «что это» в имени", "_Отчет по замечаниям КЖ_" in name,
          name)

    # --- 2. Запрещённые символы ---
    dirty = make("2013:9", "Объект/Тест*1?", what='Сводка: "КЖ"/КМ*', ext="xlsx")
    check("запрещённые символы заменены на «_»",
          not any(ch in dirty for ch in BAD_CHARS), dirty)
    check("перевод строки в описании → пробел",
          "\n" not in make("20139", "Объект", what="Строка1\nСтрока2")
          and "  " not in make("20139", "Объект", what="Строка1\nСтрока2"),
          make("20139", "Объект", what="Строка1\nСтрока2"))

    # --- 3. Обрезка названия объекта до 100 символов ---
    long_obj = "Я" * 150
    cut = make("20139", long_obj)
    body = cut[len("20139_"):]
    obj_part = body.split("_Отчет по замечаниям КЖ_")[0]
    check("название объекта обрезано до 100 символов",
          len(obj_part) == utl.PROJECT_NAME_MAX_LEN
          and utl.PROJECT_NAME_MAX_LEN == 100,
          f"длина части объекта: {len(obj_part)}")

    # --- 4. Общая длина имени ≤ 200 ---
    huge = make("20139", "Я" * 500,
                what="Очень длинное описание выгрузки " * 10)
    check("имя файла не длиннее 200 символов",
          len(huge) <= 200 and utl.EXPORT_FILENAME_MAX_LEN == 200,
          f"{len(huge)} символов: {huge}")
    real_len = len(real)
    check("имя с реальным названием объекта ≤ 200 символов",
          real_len <= 200, f"{real_len} символов")

    # --- 5. Фолбэк без переменных (старый .env на сервере) ---
    plain = make("", "", what="Отчет по замечаниям КЖ")
    check("пустые PROJECT_* → прежний вид без префикса",
          plain == "Отчет по замечаниям КЖ_20261210_1130.xlsx", plain)
    with patch.object(utl._config, "PROJECT_CODE", ""), \
            patch.object(utl._config, "PROJECT_NAME", ""):
        empty_real = export_filename("Сводный план", "pdf")
    check("фолбэк работает и в реальном вызове (без патча времени)",
          empty_real.startswith("Сводный план_")
          and empty_real.endswith(".pdf")
          and "20139" not in empty_real, empty_real)

    # --- 6. Дата ГГГГММДД_ЧЧММ ---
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

    # --- 7. Пример для отчёта ---
    example = make(config.PROJECT_CODE or "20139",
                   config.PROJECT_NAME or "Общественно-деловой центр",
                   what="Отчет по замечаниям КЖ")
    print("\n=== Пример имени (время 10.12.2026 11:30) ===")
    print(example)
    print(f"длина: {len(example)} символов (лимит 200)")
    check("пример ≤ 200 символов", len(example) <= 200, example)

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
