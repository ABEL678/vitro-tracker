# vitro/groups.py
"""
«№ группы замечаний» — номер группы из Витрокад, БЕЗ составного ключа.

Требование владельца
--------------------
«Выделять и сортировать № групп замечаний; каждое замечание имеет ID
и № группы — это два разных идентификатора».

Что это значит для кода
-----------------------
В Витро у замечания есть:
  * `VitroBaseLibraryItemGroupNum` — Edm.Double, номер группы (может быть null);
  * `VitroBaseLibraryItemGroupId`  — GUID группы строкой.

Показываем и фильтруем именно НОМЕР группы, как он пришёл из Витро:
    1.0  → «1»        1.5 → «1.5»        12.0 → «12»
    null → «— Без группы —» (UNKNOWN_GROUP)

Составного ключа вида `<марка>-<номер>` («АС2-1») в этом модуле больше НЕТ:
владелец его не просил, а одинаковый номер в разных комплектах — это одна
и та же группа (решение владельца). `marka_from_complex` оставлена как
утилита на будущее, но из фильтра и колонок она не используется.

Модуль не зависит от Streamlit на уровне импорта: UI-модуль фильтров
подтягивается лениво (первый вызов `marka_from_complex`), чтобы
`vitro.groups` можно было импортировать из скриптов проверки.
"""

from __future__ import annotations

import pandas as pd

# Значение «группы нет» для мультиселекта в UI и для подписи пустого номера.
UNKNOWN_GROUP = "— Без группы —"

# Имена колонок БД (см. vitro/sqlite_db.py).
GROUP_NUM_COL = "vitro_group_num"
GROUP_ID_COL = "vitro_group_id"

# Колонка-номер в таблицах UI (Все замечания, Поиск). Числовая (float + NaN),
# чтобы сортировка по клику шла как по числу, а не как по тексту.
GROUP_TABLE_COL = "№ группы"

# Мягкая палитра подсветки. Цвета присваиваются по порядковому номеру
# повторяющейся группы (не по индексу строки), поэтому соседние группы
# различаются, а одна и та же группа во всём срезе — одного цвета.
GROUP_PALETTE = (
    "#EEF3FB",   # мягкий голубой
    "#F3F7EC",   # мягкий зелёный
    "#FDF2E9",   # мягкий персиковый
    "#F4EFFA",   # мягкий сиреневый
    "#EAF6F6",   # мягкий бирюзовый
)

_UI_FILTERS = None   # ленивая ссылка на vitro.ui._filters


def _ui_filters():
    """Модуль общих фильтров (ленивый импорт — Streamlit тянется один раз)."""
    global _UI_FILTERS
    if _UI_FILTERS is None:
        from vitro.ui import _filters as mod
        _UI_FILTERS = mod
    return _UI_FILTERS


# ---------------------------------------------------------------------------
#  Марка комплекта (утилита на будущее, в фильтре не участвует)
# ---------------------------------------------------------------------------
def marka_from_complex(complex_code) -> str:
    """2-й блок шифра комплекта в верхнем регистре.

    «АТ-РД-АС2-С-00» → «АС2»; пустой/мусорный шифр → "".

    Логика не дублируется: вызывается `_extract_2nd_block` из
    `vitro/ui/_filters.py`. Любой сбой (в т.ч. отсутствие Streamlit)
    не должен ронять вкладку — возвращаем пустую строку.
    """
    try:
        return _ui_filters()._extract_2nd_block(complex_code) or ""
    except Exception:  # noqa: BLE001 — мусорный шифр не должен падать
        return ""


# ---------------------------------------------------------------------------
#  Номер группы: число ↔ подпись
# ---------------------------------------------------------------------------
def group_number(value) -> float | None:
    """Номер группы как число: 1.0 → 1.0, «1.5» → 1.5, None/NaN/мусор → None."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", ".")
        if not text:
            return None
        value = text
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:          # NaN
        return None
    return num


def _num_text(value) -> str:
    """Номер группы → строка без хвоста «.0»: 1.0 → «1», 1.5 → «1.5»."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ""
        num = group_number(text)
        if num is None:
            return text          # не число — отдаём как есть (например UNKNOWN_GROUP)
        value = num
    num = group_number(value)
    if num is None:
        return ""
    if num.is_integer():
        return str(int(num))
    return f"{num:g}"


def group_label(value) -> str:
    """Человекочитаемая подпись номера группы.

    `group_label(1)`   → «1»
    `group_label(12.0)`→ «12»
    `group_label(1.5)` → «1.5»
    `group_label(None)`→ «— Без группы —»
    Строка (например само `UNKNOWN_GROUP`) возвращается без изменений —
    так эту функцию можно передавать в `format_func` мультиселекта.
    """
    text = _num_text(value)
    return text or UNKNOWN_GROUP


# ---------------------------------------------------------------------------
#  Работа с DataFrame
# ---------------------------------------------------------------------------
def _numbers(df: pd.DataFrame, nums: dict | None = None,
             num_col: str = GROUP_NUM_COL,
             id_col: str = "id") -> pd.Series:
    """Числовой ряд номеров групп для переданного среза (float, NaN — нет группы).

    Откуда номер:
      1) готовая колонка `№ группы` (срез уже прошёл через add_group_num);
      2) колонка `vitro_group_num` в самом срезе (результаты Поиска);
      3) словарь `nums` {id замечания: номер} — когда срез пришёл из общего
         загрузчика `_load_all_categorized` без этих полей;
      4) иначе — группы нет (NaN, до синхронизации).
    """
    if df is None or df.empty:
        return pd.Series([], dtype="float64")

    if GROUP_TABLE_COL in df.columns:
        raw = df[GROUP_TABLE_COL]
    elif num_col in df.columns:
        raw = df[num_col]
    elif nums is not None and id_col in df.columns:
        raw = df[id_col].map(nums)
    else:
        raw = pd.Series([None] * len(df), index=df.index)

    return pd.to_numeric(raw, errors="coerce").astype("float64")


def add_group_num(df: pd.DataFrame, nums: dict | None = None,
                  num_col: str = GROUP_NUM_COL,
                  id_col: str = "id") -> pd.DataFrame:
    """Возвращает копию среза с числовой колонкой `№ группы` (float + NaN)."""
    if df is None:
        return df
    out = df.copy()
    out[GROUP_TABLE_COL] = _numbers(out, nums=nums, num_col=num_col,
                                    id_col=id_col)
    return out


def group_options(df: pd.DataFrame, nums: dict | None = None,
                  num_col: str = GROUP_NUM_COL,
                  id_col: str = "id") -> list:
    """Варианты мультиселекта: реальные номера групп среза + «Без группы».

    Номера — числа (1.0, 1.5, …), подпись даёт `group_label`.
    «— Без группы —» попадает в конец, только если в срезе действительно
    есть замечания без группы.
    """
    numbers = _numbers(df, nums=nums, num_col=num_col, id_col=id_col)
    known = sorted({float(v) for v in numbers.dropna().tolist()})
    if bool(numbers.isna().any()):
        known.append(UNKNOWN_GROUP)
    return known


def filter_by_group(df: pd.DataFrame, selected=(),
                    nums: dict | None = None,
                    num_col: str = GROUP_NUM_COL,
                    id_col: str = "id") -> pd.DataFrame:
    """Оставляет ВСЕ строки выбранных номеров групп.

    Пустой выбор → срез без изменений. `UNKNOWN_GROUP` в выборе добавляет
    замечания без группы. Одинаковый номер в разных комплектах — одна
    группа (решение владельца), поэтому по комплекту ничего не разделяем.
    """
    if df is None or df.empty or not selected:
        return df

    wanted_nums = {n for n in (group_number(v) for v in selected)
                   if n is not None}
    want_unknown = any(isinstance(v, str) and v.strip() == UNKNOWN_GROUP
                       for v in selected)
    if not wanted_nums and not want_unknown:
        return df

    numbers = _numbers(df, nums=nums, num_col=num_col, id_col=id_col)
    mask = numbers.isin(wanted_nums)
    if want_unknown:
        mask = mask | numbers.isna()
    return df[mask]


def sort_by_group(df: pd.DataFrame, col: str = GROUP_TABLE_COL) -> pd.DataFrame:
    """Стабильная сортировка по номеру группы: пустые — в конец."""
    if df is None or df.empty or col not in df.columns:
        return df
    return df.sort_values(col, kind="stable", na_position="last")


def highlight_groups(df: pd.DataFrame, col: str = GROUP_TABLE_COL,
                     palette: tuple = GROUP_PALETTE):
    """Подсветка строк, чей № группы встречается в срезе больше одного раза.

    Возвращает `pandas.Styler`, если подсвечивать есть что, иначе —
    исходный DataFrame как есть (пустой срез и срез без групп не падают
    и не тянет за собой Styler вообще).

    Только фон, никакого форматирования значений: форматирование остаётся
    за `column_config` (он имеет приоритет над Styler — так требует
    документация Streamlit 1.64), поэтому `LinkColumn` «Витро» и
    `NumberColumn` «№ группы» продолжают работать.
    """
    if df is None or df.empty or col not in df.columns:
        return df

    numbers = pd.to_numeric(df[col], errors="coerce")
    counts = numbers.dropna().value_counts()
    repeated = sorted(float(v) for v in counts[counts > 1].index)
    if not repeated:
        return df

    colours = {
        num: palette[i % len(palette)]
        for i, num in enumerate(repeated)
    }

    def _row_style(row) -> list[str]:
        num = group_number(row[col])
        css = colours.get(num, "") if num is not None else ""
        return [f"background-color: {css}" if css else ""] * len(row)

    return df.style.apply(_row_style, axis=1)
