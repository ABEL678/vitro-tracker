# vitro/groups.py
"""
«№ группы замечаний» — составной ключ для показа и фильтрации.

Зачем составной ключ
--------------------
В Витро у замечания есть номер группы (`VitroBaseLibraryItemGroupNum`,
Edm.Double, может быть null) и GUID группы (`VitroBaseLibraryItemGroupId`).
Голый номер группы показывать нельзя: у разных комплектов нумерация
своя, и «группа 1» стилобата смешается с «группой 1» корпуса.

Поэтому ключ — `<марка комплекта>-<№ группы>`:
    шифр «АТ-РД-АС2-С-00» + номер 1   →  «АС2-1»
    тот же шифр + номер 1.5           →  «АС2-1.5»
    номер пуст (null)                 →  "" (в UI — «— Без группы —»)

Марка — 2-й блок шифра (та же логика, что в фильтре «Марка комплекта»,
`vitro/ui/_filters.py::_extract_2nd_block`; здесь она переиспользуется,
а не дублируется).

Модуль не зависит от Streamlit на уровне импорта: UI-модуль фильтров
подтягивается лениво (первый вызов), чтобы `vitro.groups` можно было
импортировать из скриптов проверки без рантайма Streamlit.
"""

from __future__ import annotations

import pandas as pd

# Значение «группы нет» для мультиселекта в UI.
UNKNOWN_GROUP = "— Без группы —"

# Имена колонок БД (см. vitro/sqlite_db.py) и служебной колонки DataFrame.
GROUP_NUM_COL = "vitro_group_num"
GROUP_ID_COL = "vitro_group_id"
GROUP_KEY_COL = "_group_key"

_UI_FILTERS = None   # ленивая ссылка на vitro.ui._filters


def _ui_filters():
    """Модуль общих фильтров (ленивый импорт — Streamlit тянется один раз)."""
    global _UI_FILTERS
    if _UI_FILTERS is None:
        from vitro.ui import _filters as mod
        _UI_FILTERS = mod
    return _UI_FILTERS


# ---------------------------------------------------------------------------
#  Марка комплекта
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
#  Ключ группы
# ---------------------------------------------------------------------------
def _num_text(group_num) -> str:
    """Номер группы → строка без хвостовых нулей: 1.0 → «1», 1.5 → «1.5»."""
    if group_num is None:
        return ""
    if isinstance(group_num, str):
        return group_num.strip()
    try:
        value = float(group_num)
    except (TypeError, ValueError):
        return str(group_num).strip()
    if value != value:          # NaN
        return ""
    if value.is_integer():
        return str(int(value))
    return f"{value:g}"


def group_key(marka, group_num) -> str:
    """Составной ключ группы `<марка>-<№>`; пустая строка — группы нет.

    `group_key("АС2", 1)` → «АС2-1»
    `group_key("АС2", 1.5)` → «АС2-1.5»
    `group_key("АС2", None)` → ""
    Без марки ключ не собирается (иначе номер смешал бы комплекты).
    """
    num = _num_text(group_num)
    if not num:
        return ""
    marka_t = str(marka).strip().upper() if marka else ""
    if not marka_t:
        return ""
    return f"{marka_t}-{num}"


def group_key_from_row(complex_code, group_num) -> str:
    """Ключ группы прямо из строки: шифр комплекта + номер группы."""
    return group_key(marka_from_complex(complex_code), group_num)


def _sort_key(key: str) -> tuple:
    """Естественная сортировка ключей: марка, затем номер как число."""
    marka, _, num = key.rpartition("-")
    try:
        num_value = float(num)
    except ValueError:
        num_value = 0.0
    return (marka, num_value, key)


# ---------------------------------------------------------------------------
#  Работа с DataFrame
# ---------------------------------------------------------------------------
def _complex_col(df: pd.DataFrame) -> str:
    """Колонка шифра комплекта: `complex` или «Комплект» (как в _filters)."""
    for name in ("complex", "Комплект"):
        if name in df.columns:
            return name
    return ""


def add_group_key(df: pd.DataFrame, nums: dict | None = None,
                  num_col: str = GROUP_NUM_COL,
                  id_col: str = "id") -> pd.DataFrame:
    """Возвращает копию среза с колонкой `_group_key`.

    Откуда номер группы:
      1) колонка `vitro_group_num` в самом срезе (Запросы Поиска);
      2) словарь `nums` {id замечания: номер} — когда срез пришёл из
         общего загрузчика `_load_all_categorized` без этих полей;
      3) иначе — группы нет (пустая строка, до синхронизации).
    """
    if df is None or df.empty:
        return df
    out = df.copy()
    complex_col = _complex_col(out)

    if num_col in out.columns:
        numbers = out[num_col]
    elif nums is not None and id_col in out.columns:
        numbers = out[id_col].map(nums)
    else:
        numbers = pd.Series([None] * len(out), index=out.index)

    if not complex_col:
        out[GROUP_KEY_COL] = ""
        return out

    out[GROUP_KEY_COL] = [
        group_key_from_row(complex_code, num)
        for complex_code, num in zip(out[complex_col], numbers)
    ]
    return out


def group_options(df: pd.DataFrame, nums: dict | None = None,
                  num_col: str = GROUP_NUM_COL,
                  id_col: str = "id") -> list[str]:
    """Список ключей для мультиселекта по переданному срезу (сортирован).

    «— Без группы —» попадает в конец списка, только если в срезе
    действительно есть замечания без группы.
    """
    keys = _keys(df, nums, num_col, id_col)
    shown = sorted({k for k in keys if k}, key=_sort_key)
    if any(k == "" for k in keys):
        shown.append(UNKNOWN_GROUP)
    return shown


def _keys(df: pd.DataFrame, nums: dict | None, num_col: str,
          id_col: str) -> list[str]:
    if df is None or df.empty:
        return []
    if GROUP_KEY_COL in df.columns:
        return [str(v) for v in df[GROUP_KEY_COL].fillna("")]
    keyed = add_group_key(df, nums=nums, num_col=num_col, id_col=id_col)
    if keyed is None or GROUP_KEY_COL not in keyed.columns:
        return []
    return [str(v) for v in keyed[GROUP_KEY_COL].fillna("")]


def filter_by_group_keys(df: pd.DataFrame, keys=(), nums: dict | None = None,
                         num_col: str = GROUP_NUM_COL,
                         id_col: str = "id") -> pd.DataFrame:
    """Оставляет строки, чей ключ группы входит в выбранные `keys`.

    Пустой выбор → срез без изменений. Значение `UNKNOWN_GROUP`
    в `keys` добавляет замечания без группы.
    """
    if df is None or df.empty or not keys:
        return df
    wanted = {str(k) for k in keys}
    keyed = add_group_key(df, nums=nums, num_col=num_col, id_col=id_col)
    if keyed is None or GROUP_KEY_COL not in keyed.columns:
        return df

    mask = keyed[GROUP_KEY_COL].isin(wanted - {UNKNOWN_GROUP})
    if UNKNOWN_GROUP in wanted:
        mask = mask | (keyed[GROUP_KEY_COL] == "")
    return df[mask]
