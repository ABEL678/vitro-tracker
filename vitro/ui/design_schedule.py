# vitro/ui/design_schedule.py
"""
📅 График проектирования — таблица основных комплектов из ведомости.

Первый шаг вкладки: показываем ТОЛЬКО таблицу из «Ведомости основных
комплектов» (таблица `plan_kits` в SQLite) — с фильтрами и выгрузкой
в Excel. Сам график (сроки, диаграмма) встанет на это же место
следующим шагом; порядок и данные таблицы под это уже готовы.

Структура вкладки (сверху вниз):
  1. Заголовок «📅 График проектирования» + подпись об источнике данных.
  2. Фильтры: мультиселекты «Дисциплина», «Раздел», «Здание» (значения —
     из загруженного среза; пусто = все) и строка поиска по шифру /
     наименованию (вхождение без учёта регистра). Ключи виджетов — с
     префиксом `ds_`, чтобы не совпадать с ключами других вкладок.
  3. Таблица (`st.dataframe`, не редактор) из пяти колонок строго в
     порядке `SCHEDULE_COLUMNS`:
       «Шифр РД», «Дисциплина», «Раздел», «Здание»,
       «Наименование основного комплекта».
  4. Кнопка «📥 Выгрузить в Excel» — отфильтрованная таблица в её
     итоговом порядке колонок (русские заголовки), имя файла — только
     через `vitro/ui/_utils.py::export_filename`.

«Здание»: отдельного столбца в `plan_kits` нет. Значение вычисляется из
шифра комплекта — 4-й блок (`_extract_4th_block`) и общий справочник
`BLOCK_OPTIONS` в `vitro/ui/_filters.py` (та же логика, что у фильтра
«Расположение»). Обратное преобразование «код блока → подпись» живёт
там же — `block_label_from_code()`; здесь своей копии словаря нет.
Неизвестный или пустой блок → пустая строка.

Пустой `plan_kits` (ведомость ещё не загружена): понятное сообщение,
таблицы и кнопки выгрузки нет, исключений не поднимаем.
"""

from __future__ import annotations

import io

import pandas as pd
import streamlit as st

from vitro import groups
from vitro.sqlite_db import load_plan_kits
from vitro.ui._filters import BLOCK_OPTIONS, block_label_from_code
from vitro.ui._utils import export_filename

# ---------------------------------------------------------------------------
#  Константы
# ---------------------------------------------------------------------------
# Колонки таблицы — строго в этом порядке (ТЗ владельца).
SCHEDULE_COLUMNS = [
    "Шифр РД",
    "Дисциплина",
    "Раздел",
    "Здание",
    "Наименование основного комплекта",
]

# Сообщение для пустой ведомости (plan_kits пуст).
EMPTY_MESSAGE = ("Ведомость не загружена — загрузите её на вкладке "
                 "«План выдачи»")

# Имя и лист выгрузки Excel.
EXPORT_WHAT = "График проектирования"
EXPORT_SHEET = "График проектирования"

# Ключи виджетов — только с префиксом `ds_`.
KEY_DISC = "ds_disc"
KEY_SECT = "ds_sect"
KEY_BUILDING = "ds_building"
KEY_SEARCH = "ds_search"
KEY_TABLE = "ds_table"
KEY_EXPORT = "ds_export"


# ---------------------------------------------------------------------------
#  Данные → таблица вкладки
# ---------------------------------------------------------------------------
def _cell(value) -> str:
    """Значение ячейки → строка: None/NaN → "", иначе текст без краёв."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _values(df: pd.DataFrame, column: str) -> list[str]:
    """Значения колонки среза строками; нет колонки — пустые строки."""
    if column not in df.columns:
        return [""] * len(df)
    return [_cell(v) for v in df[column].tolist()]


def build_schedule(df: pd.DataFrame) -> pd.DataFrame:
    """Срез `plan_kits` → таблица вкладки (5 колонок, пустые — "").

    Пустой/отсутствующий срез → пустая таблица с теми же колонками.
    «Здание» считается из шифра через общий справочник BLOCK_OPTIONS
    (`block_label_from_code`); неизвестный блок → "".
    """
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)

    codes = _values(df, "code")
    return pd.DataFrame({
        "Шифр РД": codes,
        "Дисциплина": _values(df, "discipline"),
        "Раздел": _values(df, "section"),
        "Здание": [block_label_from_code(code) for code in codes],
        "Наименование основного комплекта": _values(df, "name"),
    }, columns=SCHEDULE_COLUMNS)


# ---------------------------------------------------------------------------
#  Фильтры
# ---------------------------------------------------------------------------
def _unique(values) -> list[str]:
    """Уникальные непустые значения в алфавитном порядке."""
    return sorted({v for v in values if v})


def building_options(table: pd.DataFrame) -> list[str]:
    """Варианты фильтра «Здание» — значения среза в порядке BLOCK_OPTIONS.

    Значения, не попавшие в справочник, добавляются в конце (по алфавиту) —
    ничего не теряем.
    """
    if table is None or len(table) == 0 or "Здание" not in table.columns:
        return []
    present = _unique(table["Здание"].tolist())
    ordered = [label for label in BLOCK_OPTIONS if label in present]
    return ordered + sorted(set(present) - set(ordered))


def filter_schedule(table: pd.DataFrame,
                    disciplines: tuple | list = (),
                    sections: tuple | list = (),
                    buildings: tuple | list = (),
                    query: str = "") -> pd.DataFrame:
    """Применить фильтры вкладки к таблице.

    disciplines / sections / buildings — мультиселекты (пусто = все);
    query — поиск по шифру и наименованию (вхождение, без учёта регистра).
    Пустой срез, пустой выбор и пустая строка запроса не падают и ничего
    не отсекают.
    """
    if table is None or len(table) == 0:
        return table
    out = table
    if disciplines:
        out = out[out["Дисциплина"].isin(disciplines)]
    if sections:
        out = out[out["Раздел"].isin(sections)]
    if buildings:
        out = out[out["Здание"].isin(buildings)]

    text = _cell(query).lower()
    if text:
        codes = out["Шифр РД"].astype(str).str.lower()
        names = out["Наименование основного комплекта"].astype(str).str.lower()
        out = out[codes.str.contains(text, regex=False)
                  | names.str.contains(text, regex=False)]
    return out


# ---------------------------------------------------------------------------
#  Выгрузка
# ---------------------------------------------------------------------------
def build_export(table: pd.DataFrame) -> bytes:
    """Отфильтрованная таблица → XLSX в память (порядок колонок сохранён)."""
    data = table if table is not None else pd.DataFrame(columns=SCHEDULE_COLUMNS)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        data.to_excel(writer, index=False, sheet_name=EXPORT_SHEET)
    return buf.getvalue()


# ---------------------------------------------------------------------------
#  Рендер вкладки
# ---------------------------------------------------------------------------
def render():
    """Вкладка «📅 График проектирования» — таблица комплектов."""
    st.header("📅 График проектирования")
    st.caption("Данные — «Ведомость основных комплектов»: шифры, "
               "дисциплины, разделы и наименования основных комплектов.")

    try:
        kits = load_plan_kits()
    except Exception as exc:  # noqa: BLE001 — вкладка не должна падать
        st.error(f"Не удалось прочитать ведомость основных комплектов: {exc}")
        return

    if kits is None or len(kits) == 0:
        st.info(EMPTY_MESSAGE)
        return

    table = build_schedule(kits)

    with st.expander("Фильтры", expanded=True):
        c1, c2, c3 = st.columns(3)
        with c1:
            sel_disc = st.multiselect(
                "Дисциплина",
                options=_unique(table["Дисциплина"].tolist()),
                placeholder="Все",
                key=KEY_DISC,
            )
        with c2:
            sel_sect = st.multiselect(
                "Раздел",
                options=_unique(table["Раздел"].tolist()),
                placeholder="Все",
                key=KEY_SECT,
            )
        with c3:
            sel_building = st.multiselect(
                "Здание",
                options=building_options(table),
                placeholder="Все",
                key=KEY_BUILDING,
                help="Берётся из 4-го блока шифра комплекта — той же "
                     "логикой, что фильтр «Расположение» на других вкладках.",
            )
        query = st.text_input(
            "Поиск по шифру или наименованию",
            placeholder="например: КЖ1",
            key=KEY_SEARCH,
        )

    filtered = filter_schedule(table, sel_disc, sel_sect, sel_building, query)

    st.caption(f"Показано **{len(filtered)}** из **{len(table)}** комплектов.")

    if len(filtered) == 0:
        st.info("Нет комплектов по выбранным фильтрам.")
        return

    st.dataframe(
        groups.zebra_only(filtered),
        width="stretch",
        hide_index=True,
        height=600,
        key=KEY_TABLE,
        column_config={
            "Шифр РД": st.column_config.TextColumn(width=230),
            "Дисциплина": st.column_config.TextColumn(width=120),
            "Раздел": st.column_config.TextColumn(width=110),
            "Здание": st.column_config.TextColumn(width=190),
            "Наименование основного комплекта": st.column_config.TextColumn(
                width=560),
        },
    )

    st.download_button(
        "📥 Выгрузить в Excel",
        data=build_export(filtered),
        file_name=export_filename(EXPORT_WHAT),
        mime=(
            "application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet"
        ),
        key=KEY_EXPORT,
    )
