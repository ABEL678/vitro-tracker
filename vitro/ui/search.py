# vitro/ui/search.py
"""
🔍 Поиск — поиск по тексту замечаний с фильтрами и экспортом.

Возможности:
  - Полнотекстовый поиск (LIKE %text%).
  - Каскадные фильтры: дисциплина → раздел → комплект.
  - Дополнительные фильтры: статус, автор, категория.
  - KPI по результатам: количество, распределение.
  - Экспорт результатов в Excel.
"""

import io

import pandas as pd
import streamlit as st

from vitro import exclusions, groups
from vitro.ui._utils import export_filename
from vitro.sqlite_db import get_conn
from vitro._cache import versioned_cache
from vitro.time_utils import db_to_msk_text
from vitro.ui._filters import (
    _filter_by_blocks,
    _filter_by_marka,
    _sheet_groups_to_sql,
    render_standard_filters,
)
from vitro.ui._urls import build_vitro_comment_url


# ---------------------------------------------------------------------------
#  Константы
# ---------------------------------------------------------------------------
CAT_1 = "Принято/корректное"
CAT_2 = "Формальное/нет влияния на СМР"
CAT_3 = "Доп.требование/отсутствует в ТЗ"
CAT_4 = "Не принято/нарушение ТНПА"

CATEGORIES = [CAT_1, CAT_2, CAT_3, CAT_4]

STATUSES = [
    "Новое", "Принято в работу", "Не принято",
    "К обсуждению", "Выполнено", "Закрыто", "Аннулировано",
]

# Порядок колонок таблицы результатов: «№ группы» — сразу после «ID»
# (требование владельца). Остальные колонки — как были.
_SEARCH_COLUMNS = [
    "ID", groups.GROUP_TABLE_COL, "Комплект", "Лист", "Название листа",
    "Замечание", "Статус", "Автор", "Создано", "Категория", "Витро",
]


def _order_search_columns(view: pd.DataFrame) -> pd.DataFrame:
    """Порядок колонок результатов: ТЗ владельца, неожиданные — в конец."""
    head = [c for c in _SEARCH_COLUMNS if c in view.columns]
    tail = [c for c in view.columns if c not in head]
    return view[head + tail]


# ---------------------------------------------------------------------------
#  Справочники — общий модуль _filters.py (дисциплины / разделы / комплекты),
#  авторы — локальный справочник поиска
# ---------------------------------------------------------------------------
@versioned_cache(600)
def _load_author_options() -> list[str]:
    with get_conn() as conn:
        return [r["author"] for r in conn.execute("""
            SELECT DISTINCT c.author AS author FROM comments c
            WHERE c.author IS NOT NULL AND c.author <> ''
              AND """ + exclusions.sql_keep_comment("c") + """
            ORDER BY c.author
        """)]


# ---------------------------------------------------------------------------
#  Основной поиск
# ---------------------------------------------------------------------------
@versioned_cache(300)   # повторный тот же запрос — мгновенно
def _search_comments(query: str,
                     disciplines=(), sections=(), kits=(),
                     statuses=(), authors=(), categories=(),
                     complex_mask: str = "",
                     sheet_groups=(),
                     limit: int = 2000) -> pd.DataFrame:
    """
    Поиск замечаний по подстроке с фильтрами.
    Возвращает DataFrame с полной информацией.
    """
    q = """
        SELECT
            c.id AS "ID",
            d.discipline AS discipline,
            d.section AS section,
            d.complex AS "Комплект",
            REPLACE(REPLACE(d.leaf, '.pdf', ''), '.PDF', '') AS "Лист",
            d.name AS "Название листа",
            c.comment AS "Замечание",
            c.status AS "Статус",
            c.author AS "Автор",
            c.created AS "Создано",
            c.category AS "Категория",
            c.vitro_group_num AS vitro_group_num,
            d.vitro_guid AS vitro_guid,
            d.vitro_version AS vitro_version
        FROM comments c
        JOIN documents d ON c.doc_id = d.id
        WHERE 1=1
    """
    params: list = []

    # Единый фильтр исключённых листов (v1.5)
    q += f" AND {exclusions.sql_keep_doc('d')}"

    if query and query.strip():
        q += " AND LOWER(c.comment) LIKE LOWER(?)"
        params.append(f"%{query.strip()}%")

    if disciplines:
        q += f" AND d.discipline IN ({','.join('?' * len(disciplines))})"
        params += list(disciplines)
    if sections:
        q += f" AND d.section IN ({','.join('?' * len(sections))})"
        params += list(sections)
    if kits:
        q += f" AND d.complex IN ({','.join('?' * len(kits))})"
        params += list(kits)

    # Фильтр по маске комплекта (LIKE)
    if complex_mask and complex_mask.strip():
        q += " AND LOWER(d.complex) LIKE LOWER(?)"
        params.append(f"%{complex_mask.strip()}%")
    if statuses:
        q += f" AND c.status IN ({','.join('?' * len(statuses))})"
        params += list(statuses)
    if authors:
        q += f" AND c.author IN ({','.join('?' * len(authors))})"
        params += list(authors)
    if categories:
        q += f" AND c.category IN ({','.join('?' * len(categories))})"
        params += list(categories)
    if sheet_groups:
        cond, extra_params = _sheet_groups_to_sql(sheet_groups, "d")
        if cond:
            q += cond
            params += extra_params

    q += " ORDER BY c.created DESC LIMIT ?"
    params.append(limit)

    with get_conn() as conn:
        return pd.read_sql(q, conn, params=params)


# ---------------------------------------------------------------------------
#  KPI по результатам
# ---------------------------------------------------------------------------
def _render_kpi(df: pd.DataFrame):
    total = len(df)
    if total == 0:
        return

    st.markdown(f"##### 🎯 Найдено замечаний: **{total:,}**".replace(",", " "))

    c1, c2, c3, c4, c5 = st.columns(5)

    def count_by(col, val):
        return int((df[col] == val).sum())

    c1.metric("Принято/корректное",       count_by("Категория", CAT_1))
    c2.metric("Формальное",               count_by("Категория", CAT_2))
    c3.metric("Доп.треб.",                count_by("Категория", CAT_3))
    c4.metric("Не принято/нарушение",     count_by("Категория", CAT_4))
    c5.metric("Без категории",
              int(df["Категория"].isna().sum()
                  + (df["Категория"] == "").sum()))


# ---------------------------------------------------------------------------
#  Экспорт в Excel
# ---------------------------------------------------------------------------
def _export_to_excel(df: pd.DataFrame, query: str) -> bytes:
    """Формирует XLSX в память и возвращает байты."""
    buf = io.BytesIO()

    drop_cols = ["discipline", "section", "vitro_guid", "vitro_version",
                 "vitro_group_num"]
    export_df = df.drop(columns=drop_cols, errors="ignore").copy()
    export_df = _order_search_columns(export_df)

    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        export_df.to_excel(writer, index=False, sheet_name="Результаты поиска")

        # Автоширина
        ws = writer.sheets["Результаты поиска"]
        for col_idx, col_name in enumerate(export_df.columns, start=1):
            max_len = max(
                len(str(col_name)),
                export_df[col_name].astype(str).str.len().max() if len(export_df) else 0,
            )
            ws.column_dimensions[chr(64 + col_idx)].width = min(max_len + 2, 80)

    buf.seek(0)
    return buf.getvalue()


# ---------------------------------------------------------------------------
#  Рендер
# ---------------------------------------------------------------------------
def render():
    st.header("🔍 Поиск по замечаниям")
    st.caption(
        "Полнотекстовый поиск по тексту замечаний с фильтрами и экспортом. "
        "Начните вводить запрос — результаты появятся ниже."
    )

    # --- Строка поиска ---
    query = st.text_input(
        "Поисковый запрос",
        placeholder="например: фундаментная плита / арматура / высотная отметка",
        key="search_query",
    )

    # --- Каскадные фильтры (единый стандарт) ---
    author_options = _load_author_options()

    def _search_extra_row():
        c_a1, c_a2, c_a3 = st.columns(3)
        with c_a1:
            complex_mask = st.text_input(
                "Маска комплекта (поиск по подстроке)",
                placeholder="например: -С- для стилобата, КЖ для конструкций",
                key="search_complex_mask",
                help="Показывает только комплекты, в шифре которых есть эта "
                     "подстрока. Регистронезависимо.",
            )
        with c_a2:
            sel_author = st.multiselect(
                "Автор", author_options,
                placeholder="Все авторы", key="search_author")
        with c_a3:
            sel_category = st.multiselect(
                "Категория", CATEGORIES,
                placeholder="Все категории", key="search_category")

        c_b1, c_b2 = st.columns(2)
        with c_b1:
            limit = st.number_input(
                "Лимит результатов", min_value=100, max_value=10000,
                value=2000, step=100, key="search_limit",
                help="Максимум строк, которые будут загружены для отображения",
            )
        with c_b2:
            show_all = st.checkbox(
                "Показывать всё без запроса", value=False,
                key="search_show_all",
                help="Если выключено, результаты появятся только после "
                     "ввода запроса",
            )
        return {
            "complex_mask": complex_mask or "",
            "author": tuple(sel_author),
            "category": tuple(sel_category),
            "limit": int(limit),
            "show_all": bool(show_all),
        }

    # Поиск ищет также по «Закрыто» и «Аннулировано» — поэтому расширенный
    # список статусов замечаний вместо стандартных пяти.
    flt = render_standard_filters(
        key_prefix="search_",
        expander_label="🎛 Фильтры",
        remark_status_options=tuple(STATUSES),
        extra_row=_search_extra_row,
    )

    sel_disc = flt["disc"]
    sel_section = flt["section"]
    sel_kit = flt["kits"]
    sel_marka = flt["marka"]
    sel_status = flt["remark_statuses"]
    sel_sheet_groups = flt["sheet_groups"]
    complex_mask = flt["extra"].get("complex_mask", "")
    sel_author = list(flt["extra"].get("author", ()))
    sel_category = list(flt["extra"].get("category", ()))
    limit = flt["extra"].get("limit", 2000)
    show_all = flt["extra"].get("show_all", False)

    # --- Условия запуска поиска ---
    if not query.strip() and not show_all:
        st.info("💡 Введите поисковый запрос — например, «фундамент» или «арматура».")
        return

    # --- Поиск ---
    with st.spinner("Поиск..."):
        df = _search_comments(
            query=query,
            disciplines=tuple(sel_disc) if sel_disc else (),
            sections=tuple(sel_section) if sel_section else (),
            kits=tuple(sel_kit) if sel_kit else (),
            statuses=tuple(sel_status) if sel_status else (),
            authors=tuple(sel_author) if sel_author else (),
            categories=tuple(sel_category) if sel_category else (),
            complex_mask=complex_mask,
            sheet_groups=tuple(sel_sheet_groups) if sel_sheet_groups else (),
            limit=int(limit),
        )

    # Фильтр по расположению (4-й блок шифра) — в Python после SQL
    if flt["block_codes"] and not df.empty:
        df = _filter_by_blocks(df, flt["block_codes"])

    if df.empty:
        st.warning(f"Ничего не найдено по запросу «{query}» с текущими фильтрами.")
        return

    # «Создано» — дата из БД: в UTC, поэтому переводим в МСК и в формат
    # «ДД.ММ.ГГГГ ЧЧ:ММ», как в «Авторах / Все замечания». Колонка остаётся
    # текстом: этот же срез уходит в Excel-выгрузку.
    df = df.copy()
    if "Создано" in df.columns:
        df["Создано"] = db_to_msk_text(df["Создано"])

    # «№ группы» (требование владельца): отдельный идентификатор рядом с ID.
    # Номер группы реальный, из Витрокад (1, 2, 1.5…); одинаковый номер
    # в разных комплектах — одна группа, по комплекту ничего не разделяем.
    df = groups.add_group_num(df, num_col=groups.GROUP_NUM_COL)
    group_opts = groups.group_options(df, num_col=groups.GROUP_NUM_COL)

    # Список групп зависит от результатов поиска: старый выбор, которого
    # больше нет в новом срезе, сбрасываем до отрисовки виджета.
    _stale_group = st.session_state.get("search_group")
    if _stale_group:
        st.session_state["search_group"] = [
            v for v in _stale_group if v in group_opts
        ]

    sel_group = st.multiselect(
        "№ группы замечаний",
        options=group_opts,
        format_func=groups.group_label,
        placeholder="Все группы",
        key="search_group",
        help="Номер группы из Витрокад: 1, 2, 1.5… Пункт «— Без группы —» — "
             "замечания без группы. Список групп собирается по текущим "
             "результатам поиска; выбор показывает ВСЕ замечания номера.",
    )
    if sel_group:
        df = groups.filter_by_group(df, tuple(sel_group),
                                    num_col=groups.GROUP_NUM_COL)
        if df.empty:
            st.warning("По выбранным номерам групп ничего не найдено.")
            return

    # Фильтр по марке (блок 2 шифра) — в Python после SQL
    marka_t = (sel_marka or "").strip()
    if marka_t:
        df = _filter_by_marka(df, marka_t)
        if df.empty:
            st.warning(
                f"По марке «{marka_t}» ничего не найдено. "
                f"Марка сравнивается точно по 2-му блоку шифра "
                f"(например, КЖ1). Лимит применён до фильтра."
            )
            return

    # --- KPI ---
    _render_kpi(df)

    st.divider()

    # --- Таблица ---
    table_df = df.drop(
        columns=["discipline", "section", "vitro_group_num"],
        errors="ignore").copy()

    # Собираем прямую ссылку на замечание в Витро
    if "vitro_guid" in table_df.columns and "vitro_version" in table_df.columns:
        table_df["_vitro_url"] = table_df.apply(
            lambda r: build_vitro_comment_url(
                r["vitro_guid"], r["vitro_version"], r["ID"]
            ),
            axis=1,
        )
        table_df = table_df.drop(columns=["vitro_guid", "vitro_version"])
        table_df = table_df.rename(columns={"_vitro_url": "Витро"})
    else:
        table_df["Витро"] = ""

    # «№ группы» — сразу после «ID» (порядок остальных колонок не меняем).
    table_df = _order_search_columns(table_df)

    # Числовая колонка: сортировка по клику идёт как по числу; пустые
    # группы стабильно уходят в конец. Фон строк — та же ненавязчивая зебра,
    # что в «Авторах» (одна функция на оба среза): чётные строки чуть темнее,
    # строки повторяющихся групп — спокойный голубой. Форматы значений
    # остаются за column_config (Styler только за цвет).
    table_df = groups.sort_by_group(table_df)
    table_shown = groups.zebra_style(table_df)

    st.dataframe(
        table_shown,
        width='stretch',
        hide_index=True,
        height=600,
        row_height=44,
        column_config={
            "№ группы": st.column_config.NumberColumn(
                "№ группы",
                format="%g",
                width=90,
                help="Номер группы замечаний из Витрокад. "
                     "Пусто — замечание без группы.",
            ),
            "Замечание":     st.column_config.TextColumn(width=520),
            "Название листа": st.column_config.TextColumn(width=420),
            "Создано":       st.column_config.TextColumn(width=140),
            "Витро": st.column_config.LinkColumn(
                "Витро",
                display_text="🔗 Открыть",
                width=90,
                help="Открыть замечание в Витро (подсветится на листе)",
            ),
        },
    )
    if (groups.GROUP_TABLE_COL in table_df.columns
            and bool(table_df[groups.GROUP_TABLE_COL].notna().any())):
        st.caption(
            "Строки с одинаковым № группы подсвечены: это замечания одной "
            "группы (по номеру), даже если они на разных комплектах."
        )

    st.caption(
        f"Показано **{len(table_df):,}** из **{len(df):,}** найденных строк "
        f"(лимит {int(limit):,}).".replace(",", " ")
    )

    # --- Экспорт ---
    st.divider()
    c1, c2 = st.columns([1, 3])
    with c1:
        if st.button("📥 Подготовить выгрузку", width='stretch',
                     key="search_prepare_export"):
            xlsx_bytes = _export_to_excel(df, query)
            st.session_state["search_export_bytes"] = xlsx_bytes
            st.session_state["search_export_filename"] = (
                export_filename("Поиск по замечаниям")
            )
            st.success("Файл готов")

    with c2:
        if "search_export_bytes" in st.session_state:
            st.download_button(
                "⬇️ Скачать Excel",
                data=st.session_state["search_export_bytes"],
                file_name=st.session_state.get(
                    "search_export_filename")
                or export_filename("Поиск по замечаниям"),
                mime=("application/vnd.openxmlformats-officedocument"
                      ".spreadsheetml.sheet"),
                width='stretch',
                key="search_download_export",
            )

    # --- Подсказка ---
    st.info(
        "💡 **Совет.** Чтобы найти замечания с определённым словом "
        "в конкретном комплекте — задайте фильтр по комплекту и введите "
        "одно слово. Поиск регистронезависимый."
    )