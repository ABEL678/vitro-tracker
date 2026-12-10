# vitro/ui/authors.py
"""
👤 Авторы — аналитика по инженерам заказчика.

Данные — из единого источника `_load_all_categorized` (deadlines.py).
Логика подсчёта — как на вкладке «Сводка по проекту».

3 под-вкладки:
  📊 Аналитика авторов — KPI, таблица авторов, детали автора.
  🔵 Ждут заказчика    — редактор категорий.
  📄 К листам A и аннулированным — список замечаний (просмотр).
"""

import io
import traceback
from datetime import datetime

import openpyxl
import pandas as pd
import plotly.express as px
import streamlit as st

from vitro import exclusions, groups
from vitro.sqlite_db import get_conn, update_category_safe
from vitro._cache import versioned_cache
from vitro.disciplines import discipline_name
from vitro.time_utils import (
    MSK_TZ_NAME,
    TABLE_DISPLAY_FMT,
    db_to_msk,
    utc_db_series_to_msk,
)
from vitro.ui._auth import ensure_user
from vitro.ui._utils import export_filename
from vitro.ui._filters import (
    _doc_status_group,
    _filter_by_blocks,
    _filter_by_marka,
    render_standard_filters,
)
from vitro.ui._urls import build_vitro_comment_url


# ---- Категории замечаний ----
CAT_1 = "Принято/корректное"
CAT_2 = "Формальное/нет влияния на СМР"
CAT_3 = "Доп.требование/отсутствует в ТЗ"
CAT_4 = "Не принято/нарушение ТНПА"

CAT_PREFIX = {
    CAT_1: "🟢",
    CAT_2: "🟡",
    CAT_3: "🔵",
    CAT_4: "🔴",
}

CAT_OPTIONS_DISPLAY = [
    f"{CAT_PREFIX[c]} {c}" for c in [CAT_1, CAT_2, CAT_3, CAT_4]
]

CAT_COLORS = {
    "Принято":       "#C6EFCE",
    "Формальное":    "#FFEB9C",
    "Доп.треб.":     "#BDD7EE",
    "Не принято":    "#FFC7CE",
    "Без категории": "#D9D9D9",
}

_CAT_PREFIX_MAP = {
    CAT_1: f"🟢 {CAT_1}",
    CAT_2: f"🟡 {CAT_2}",
    CAT_3: f"🔵 {CAT_3}",
    CAT_4: f"🔴 {CAT_4}",
}

# ---- Расположение (4-й блок шифра) — единый справочник в _filters.py ----

ALL_AUTHORS = "— Все авторы —"


def _strip_prefix(display_value: str) -> str:
    if not display_value:
        return ""
    for prefix in CAT_PREFIX.values():
        if display_value.startswith(prefix):
            return display_value[len(prefix):].strip()
    return display_value.strip()


def _collapse_repeats(df: pd.DataFrame,
                       cols: list) -> pd.DataFrame:
    """Скрывает повторяющиеся значения в колонках."""
    out = df.copy()
    key_prev = None
    for idx, row in out.iterrows():
        key = tuple(row[c] for c in cols)
        if key == key_prev:
            for c in cols:
                out.at[idx, c] = ""
        key_prev = key
    return out


# ---------------------------------------------------------------------------
#  Единый источник
# ---------------------------------------------------------------------------
@versioned_cache(3600)
def _load_all_categorized() -> pd.DataFrame:
    from vitro.ui.deadlines import _load_all_categorized as _src
    return _src()


@versioned_cache(600)
def _load_group_nums() -> dict:
    """№ группы замечаний по ID замечания (`comments.vitro_group_num`).

    Общий загрузчик `_load_all_categorized` этих полей не отдаёт (единый
    источник истины не трогаем), поэтому номера групп берутся отдельным
    дешёвым запросом и навешиваются на срез по ID. Пока синхронизация не
    принесла группы, словарь пуст — всё попадает в «— Без группы —».
    """
    try:
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT id, vitro_group_num FROM comments "
                "WHERE vitro_group_num IS NOT NULL"
            ).fetchall()
    except Exception:  # noqa: BLE001 — БД без миграции не роняет вкладку
        return {}
    return {r["id"]: r["vitro_group_num"] for r in rows}


def _with_group_num(df: pd.DataFrame) -> pd.DataFrame:
    """Срез + числовая колонка «№ группы» (float, NaN — группы нет)."""
    return groups.add_group_num(df, nums=_load_group_nums())


# ---------------------------------------------------------------------------
#  Справочники — общий модуль _filters.py (дисциплины / разделы / комплекты)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
#  Фильтрация по иерархии
# ---------------------------------------------------------------------------
def _filter_by_hierarchy(df: pd.DataFrame,
                          disciplines: tuple = (),
                          sections: tuple = (),
                          kits: tuple = (),
                          sheet_groups: tuple = (),
                          remark_statuses: tuple = (),
                          marka: str = "",
                          block_codes: tuple = ()) -> pd.DataFrame:
    if df.empty:
        return df
    out = df
    if disciplines:
        out = out[out["discipline"].isin(disciplines)]
    if sections:
        out = out[out["section"].isin(sections)]
    if kits:
        out = out[out["complex"].isin(kits)]
    if block_codes:
        out = _filter_by_blocks(out, block_codes)
    if sheet_groups:
        out = out[
            out["doc_status"].apply(_doc_status_group).isin(sheet_groups)
        ]
    if remark_statuses:
        out = out[out["status"].isin(remark_statuses)]
    if marka:
        out = _filter_by_marka(out, marka)
    return out


# ---------------------------------------------------------------------------
#  KPI
# ---------------------------------------------------------------------------
def _render_kpi(df_all: pd.DataFrame, df_ours: pd.DataFrame):
    if df_all.empty:
        st.info("Нет данных по авторам с учётом фильтров.")
        return

    total = len(df_all)
    n_authors = df_all["author"].nunique()

    cat_counts = (
        df_ours["category"].fillna("Без категории")
        .replace("", "Без категории")
        .value_counts()
    )

    st.markdown("##### 📦 Общий объём")
    st.caption(
        "Источник — Сводка по проекту. «Активных» — все замечания "
        "в 5 статусах. Категории — только по нашим 4 статусам, "
        "без замечаний к листам A и к аннулированным."
    )
    c1, c2 = st.columns(2)
    c1.metric(
        "Авторов", n_authors,
        help="Уникальных авторов замечаний в срезе.",
    )
    c2.metric(
        "Активных замечаний", f"{total:,}".replace(",", " "),
        help="Выгрузка из Витро: 5 статусов — Новое, Принято в работу, "
             "Не принято, К обсуждению, Выполнено. "
             "Включая замечания к листам A и к аннулированным.",
    )

    st.markdown("##### 🏷 Категории замечаний")
    st.caption(
        "Оценка АТП ТЛП ставится только по нашим 4 статусам "
        "(Новое, Принято в работу, Не принято, К обсуждению). "
        "Без замечаний к листам A и к аннулированным."
    )
    c1, c2, c3, c4, c5 = st.columns(5)

    c1.metric("🟢 Принято/корректное",
              f"{int(cat_counts.get(CAT_1, 0)):,}".replace(",", " "))
    c2.metric("🟡 Формальное",
              f"{int(cat_counts.get(CAT_2, 0)):,}".replace(",", " "))
    c3.metric("🔵 Доп.требование",
              f"{int(cat_counts.get(CAT_3, 0)):,}".replace(",", " "))
    c4.metric("🔴 Не принято",
              f"{int(cat_counts.get(CAT_4, 0)):,}".replace(",", " "))
    c5.metric("⚪ Без категории",
              f"{int(cat_counts.get('Без категории', 0)):,}".replace(",", " "))


# ---------------------------------------------------------------------------
#  Агрегация по авторам
# ---------------------------------------------------------------------------
@versioned_cache(3600)
def _load_authors(disciplines: tuple = (), sections: tuple = (),
                   kits: tuple = (),
                   sheet_groups: tuple = (),
                   remark_statuses: tuple = (),
                   marka: str = "",
                   block_codes: tuple = (),
                   groups_sel: tuple = ()) -> pd.DataFrame:
    df = _load_all_categorized()
    df = _filter_by_hierarchy(df, disciplines, sections, kits,
                               sheet_groups, remark_statuses, marka,
                               block_codes)

    if df.empty:
        return pd.DataFrame()

    # «№ группы»: номер группы из Витрокад (1, 2, 1.5 …), не составной ключ.
    # Выбор группы показывает ВСЕ замечания этого номера.
    if groups_sel:
        df = groups.filter_by_group(_with_group_num(df), groups_sel)
        if df.empty:
            return pd.DataFrame()

    # Просрочено им (заказчик не рассмотрел > 10 р.д.)
    customers = df[df["holder"] == "customer"]
    customers_overdue = customers[
        customers["customer_bucket"].isin(["10–30", "30–90", ">90"])
    ]
    overdue_by_author = customers_overdue.groupby("author").size()

    # Наши замечания
    ours = df[df["holder"] == "ours"].copy()
    if ours.empty:
        return pd.DataFrame()

    ours["Категория"] = (
        ours["category"].fillna("Без категории")
        .replace("", "Без категории")
    )

    rows = []
    for author, sub in ours.groupby("author"):
        if not author:
            continue

        total = len(sub)
        cat_counts = sub["Категория"].value_counts()

        cnt_1 = int(cat_counts.get(CAT_1, 0))
        cnt_2 = int(cat_counts.get(CAT_2, 0))
        cnt_3 = int(cat_counts.get(CAT_3, 0))
        cnt_4 = int(cat_counts.get(CAT_4, 0))
        cnt_none = int(cat_counts.get("Без категории", 0))
        categorized = cnt_1 + cnt_2 + cnt_3 + cnt_4

        pct_accepted = (
            round(cnt_1 / categorized * 100, 1)
            if categorized > 0 else 0.0
        )

        n_customer_overdue = int(overdue_by_author.get(author, 0))

        rows.append({
            "author": author,
            "total": total,
            "customer_overdue": n_customer_overdue,
            "cat_1": cnt_1,
            "cat_2": cnt_2,
            "cat_3": cnt_3,
            "cat_4": cnt_4,
            "cat_none": cnt_none,
            "categorized": categorized,
            "pct_accepted": pct_accepted,
        })

    result = pd.DataFrame(rows)
    return result if not result.empty else pd.DataFrame()


# ---------------------------------------------------------------------------
#  Таблица авторов
# ---------------------------------------------------------------------------
def _render_authors_table(df: pd.DataFrame):
    st.markdown("### 📋 Авторы замечаний")
    st.caption(
        "Только замечания, ожидающие ответа АТП ТЛП (без листов A "
        "и аннулированных). "
        "«Просрочено им» — заказчик не рассмотрел наш ответ > 10 р.д. "
        "Категории — оценка АТП ТЛП."
    )

    if df.empty:
        st.info("Нет данных.")
        return

    table = df[[
        "author", "total", "customer_overdue",
        "cat_1", "cat_2", "cat_3", "cat_4",
        "pct_accepted",
    ]].rename(columns={
        "author": "Автор",
        "total": "Всего выдал",
        "customer_overdue": "Просрочено им",
        "cat_1": "🟢 Принято",
        "cat_2": "🟡 Формальное",
        "cat_3": "🔵 Доп.треб.",
        "cat_4": "🔴 Не принято",
        "pct_accepted": "% принятых",
    }).sort_values("Всего выдал", ascending=False)

    st.dataframe(
        groups.zebra_only(table),
        width='stretch',
        hide_index=True,
        height=600,
        column_config={
            "% принятых": st.column_config.ProgressColumn(
                "% принятых", min_value=0, max_value=100,
                format="%.1f%%"),
        },
    )


# ---------------------------------------------------------------------------
#  Детали автора
# ---------------------------------------------------------------------------
@versioned_cache(3600)
def _load_author_by_discipline(author: str,
                                sheet_groups: tuple = (),
                                remark_statuses: tuple = (),
                                marka: str = "") -> pd.DataFrame:
    df = _load_all_categorized()
    ours = df[df["holder"] == "ours"]
    if ours.empty:
        return pd.DataFrame()

    if sheet_groups:
        ours = ours[
            ours["doc_status"].apply(_doc_status_group).isin(sheet_groups)
        ]
    if remark_statuses:
        ours = ours[ours["status"].isin(remark_statuses)]
    if marka:
        ours = _filter_by_marka(ours, marka)

    sub = ours[ours["author"] == author].copy()
    if sub.empty:
        return pd.DataFrame()

    sub["Категория"] = (
        sub["category"].fillna("Без категории").replace("", "Без категории")
    )

    rows = []
    for disc, g in sub.groupby("discipline"):
        if not disc:
            continue
        cc = g["Категория"].value_counts()
        rows.append({
            "discipline": disc,
            "n": len(g),
            "cat_1": int(cc.get(CAT_1, 0)),
            "cat_2": int(cc.get(CAT_2, 0)),
            "cat_3": int(cc.get(CAT_3, 0)),
            "cat_4": int(cc.get(CAT_4, 0)),
            "cat_none": int(cc.get("Без категории", 0)),
        })
    return pd.DataFrame(rows).sort_values("n", ascending=False)


@versioned_cache(3600)
def _load_author_comments(author: str,
                          sheet_groups: tuple = (),
                          remark_statuses: tuple = (),
                          marka: str = "") -> pd.DataFrame:
    df = _load_all_categorized()
    ours = df[df["holder"] == "ours"]
    if ours.empty:
        return pd.DataFrame()

    if sheet_groups:
        ours = ours[
            ours["doc_status"].apply(_doc_status_group).isin(sheet_groups)
        ]
    if remark_statuses:
        ours = ours[ours["status"].isin(remark_statuses)]
    if marka:
        ours = _filter_by_marka(ours, marka)

    sub = ours[ours["author"] == author].copy()
    if sub.empty:
        return pd.DataFrame()

    view = sub[[
        "id", "discipline", "complex", "sheet", "comment",
        "status", "doc_status", "created", "category",
        "vitro_guid", "vitro_version",
    ]].copy()

    # Дата — настоящий datetime в МСК (см. _to_msk)
    if "created" in view.columns:
        view["created"] = _to_msk(view["created"])

    # Собираем прямую ссылку на замечание в Витро
    view["_vitro_url"] = view.apply(
        lambda r: build_vitro_comment_url(
            r["vitro_guid"], r["vitro_version"], r["id"]
        ),
        axis=1,
    )

    view = view.drop(columns=["vitro_guid", "vitro_version"])

    view = view.rename(columns={
        "id": "ID",
        "discipline": "Дисциплина",
        "complex": "Комплект",
        "sheet": "Лист",
        "comment": "Замечание",
        "status": "Статус замечания",
        "doc_status": "Статус листа",
        "created": "Создано",
        "category": "Категория",
        "_vitro_url": "Витро",
    })
    return _order_comment_columns(view)


_CAT_LABELS = {
    CAT_1: "Принято",
    CAT_2: "Формальное",
    CAT_3: "Доп.треб.",
    CAT_4: "Не принято",
    "Без категории": "Без категории",
}

_COMMENTS_RENAME = {
    "id": "ID",
    "discipline": "Дисциплина",
    "complex": "Комплект",
    "sheet": "Лист",
    "comment": "Замечание",
    "status": "Статус замечания",
    "doc_status": "Статус листа",
    "created": "Создано",
    "category": "Категория",
    "_vitro_url": "Витро",
}

# Порядок колонок таблицы «Все замечания» и её выгрузки в Excel (ТЗ владельца).
_COMMENTS_COLUMNS = [
    "Дисциплина", "Комплект", "Лист", "Статус листа", "ID",
    "Замечание", "Витро", "Статус замечания", "Создано", "Категория",
]

# Дата «Создано»: показ в таблице и числовой формат ячейки в Excel (МСК).
# Формат и имя зоны — общие для всех вкладок (vitro/time_utils.py).
_CREATED_FMT = TABLE_DISPLAY_FMT
_MSK_TZ = MSK_TZ_NAME


def _to_msk(series):
    """ISO-UTC из БД (`2026-10-15T14:43:15Z`) → datetime64[Europe/Moscow].

    Возвращает настоящий datetime (не строку), чтобы сортировка и фильтры
    по дате работали штатно. Пустое или нераспознанное значение → NaT:
    таблица и выгрузка не падают.

    Реализация — общая: `vitro.time_utils.utc_db_series_to_msk` (её же
    зовут «Сроки», «Категории», «Поиск»), чтобы формат дат во всём
    приложении считался в одном месте.

    Почему pandas, а не `time_utils.fmt_msk`: `fmt_msk` считает, что строка
    из БД уже в МСК (`parse_msk` → `replace(tzinfo=MSK)`), — для UTC-строки
    `...Z` он теряет 3 часа, и формат у него «ДД.ММ.ГГГГ, ЧЧ:ММ».
    `tz_convert` пересчитывает по базе часовых поясов IANA: переход через
    полночь не даёт сдвига на сутки.
    """
    return utc_db_series_to_msk(series)


def _order_comment_columns(view: pd.DataFrame) -> pd.DataFrame:
    """Ставит колонки в порядок ТЗ; неожиданные колонки — в конец.

    «№ группы» — отдельный идентификатор (не часть «ID»): ставится сразу
    после «ID», когда срез пришёл с номерами групп. `_COMMENTS_COLUMNS`
    остаётся опорным порядком без группы — так же, как и раньше, колонка
    появляется только если она есть в данных.
    """
    head = [c for c in _COMMENTS_COLUMNS if c in view.columns]
    if groups.GROUP_TABLE_COL in view.columns and "ID" in head:
        head.insert(head.index("ID") + 1, groups.GROUP_TABLE_COL)
    elif groups.GROUP_TABLE_COL in view.columns:
        head.insert(0, groups.GROUP_TABLE_COL)
    tail = [c for c in view.columns if c not in head]
    return view[head + tail]


def _build_cat_data(df: pd.DataFrame) -> pd.DataFrame:
    """Данные для бублика категорий по переданному срезу."""
    cats = (df["category"].fillna("Без категории")
            .replace("", "Без категории"))
    counts = cats.value_counts()
    return pd.DataFrame([
        {"Категория": label, "Количество": int(counts.get(cat, 0))}
        for cat, label in _CAT_LABELS.items()
    ])


def _build_comments_view(df: pd.DataFrame) -> pd.DataFrame:
    """Таблица замечаний для drilldown — по текущим фильтрам."""
    cols = ["id", "discipline", "complex", "sheet", "comment",
            "status", "doc_status", "created", "category",
            groups.GROUP_TABLE_COL,
            "vitro_guid", "vitro_version"]
    cols = [c for c in cols if c in df.columns]
    view = df[cols].copy()

    # Дата — настоящий datetime в МСК (см. _to_msk)
    if "created" in view.columns:
        view["created"] = _to_msk(view["created"])

    view["_vitro_url"] = view.apply(
        lambda r: build_vitro_comment_url(
            r["vitro_guid"], r["vitro_version"], r["id"]
        ),
        axis=1,
    )

    view = view.drop(columns=["vitro_guid", "vitro_version"], errors="ignore")
    return _order_comment_columns(view.rename(columns=_COMMENTS_RENAME))


def _render_drilldown(df: pd.DataFrame, df_ours: pd.DataFrame):
    st.markdown("### 🔍 Детали автора")
    if df.empty:
        st.info("Нет данных.")
        return

    authors = [ALL_AUTHORS] + sorted(
        a for a in df["author"].dropna().unique() if a
    )

    # Сброс «залипшего» выбора, если автор пропал после смены фильтров
    if st.session_state.get("author_drill") not in authors:
        st.session_state["author_drill"] = ALL_AUTHORS

    sel = st.selectbox(
        "Выберите автора", options=authors,
        key="author_drill",
        placeholder="Начните вводить имя...",
    )

    if sel == ALL_AUTHORS:
        sub = df
        chart_df = df_ours
        pie_title = "Категории замечаний — все авторы"
    else:
        sub = df[df["author"] == sel]
        chart_df = df_ours[df_ours["author"] == sel]
        pie_title = "Категории замечаний автора"

    if sub.empty:
        st.info("Нет данных по выбранному автору.")
        return

    n_total = int(sub["total"].sum())
    n_overdue = int(sub["customer_overdue"].sum())
    cnt_1 = int(sub["cat_1"].sum())
    cnt_2 = int(sub["cat_2"].sum())
    cnt_3 = int(sub["cat_3"].sum())
    cnt_4 = int(sub["cat_4"].sum())
    cnt_none = int(sub["cat_none"].sum())
    categorized = cnt_1 + cnt_2 + cnt_3 + cnt_4
    pct_accepted = (round(cnt_1 / categorized * 100, 1)
                    if categorized > 0 else 0.0)

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Всего выдал", n_total,
              help="Замечания, ожидающие ответа АТП ТЛП.")
    c2.metric("Просрочено им", n_overdue,
              help="Заказчик не рассмотрел наш ответ > 10 р.д.")
    c3.metric("Принято", cnt_1,
              help="Оценка АТП ТЛП: замечание принято как корректное.")
    c4.metric("Не принято", cnt_4,
              help="Оценка АТП ТЛП: замечание не принимаем.")
    c5.metric("% принятых", f"{pct_accepted}%",
              help="Принято / (Принято + Формальное + Доп.треб. + "
                   "Не принято). «Без категории» не учитывается.")

    st.divider()

    col1, col2 = st.columns(2)

    with col1:
        cat_data = _build_cat_data(chart_df)
        cat_data = cat_data[cat_data["Количество"] > 0]
        if cat_data.empty:
            st.caption("Нет данных по категориям.")
        else:
            fig = px.pie(
                cat_data, names="Категория", values="Количество",
                hole=0.45, color="Категория",
                color_discrete_map=CAT_COLORS,
                title=pie_title,
            )
            fig.update_traces(
                textposition="inside", textinfo="percent",
                textfont_size=11,
            )
            fig.update_layout(
                showlegend=True,
                margin=dict(l=10, r=10, t=40, b=10),
                height=320,
            )
            st.plotly_chart(fig, width='stretch',
                            key="authors_drill_cat_pie")

    with col2:
        by_disc = (
            chart_df.groupby("discipline").size()
            .reset_index(name="n")
        )
        if by_disc.empty:
            st.caption("Нет данных по дисциплинам.")
        else:
            by_disc["label"] = by_disc["discipline"].apply(
                lambda c: f"{c} — {discipline_name(c)}")
            fig = px.bar(
                by_disc.sort_values("n", ascending=True),
                x="n", y="label", orientation="h", text="n",
                labels={"n": "Замечаний", "label": ""},
                color_discrete_sequence=["#9575CD"],
            )
            fig.update_traces(textposition="outside")
            fig.update_layout(height=max(300, 25 * len(by_disc)))
            st.plotly_chart(fig, width='stretch',
                            key="authors_drill_disc_bar")

    st.divider()

    if sel == ALL_AUTHORS:
        st.markdown("**Все замечания — все авторы**")
    else:
        st.markdown(f"**Все замечания автора `{sel}`**")

    if chart_df.empty:
        st.info("Нет замечаний по текущим фильтрам.")
        return

    # Ограничиваем вывод, чтобы браузер не зависал
    MAX_ROWS = 500
    n_details = len(chart_df)
    details = _build_comments_view(chart_df.head(MAX_ROWS))

    if n_details > MAX_ROWS:
        n_details_fmt = f"{n_details:,}".replace(",", " ")
        st.caption(
            f"Показано **{MAX_ROWS}** из **{n_details_fmt}** замечаний."
        )

    if details.empty:
        st.info("У автора нет замечаний.")
        return

    # «№ группы» — числовая колонка: сортировка по клику идёт как по числу,
    # пустые группы стабильно уходят в конец. Фон строк — ненавязчивая зебра
    # (чётные строки чуть темнее) + приглушённая подсветка строк, чей номер
    # группы встречается в срезе больше одного раза. Одна функция на оба
    # больших среза; форматы значений остаются за column_config.
    details = groups.sort_by_group(details)
    shown = groups.zebra_style(details)
    has_groups = (
        groups.GROUP_TABLE_COL in details.columns
        and bool(details[groups.GROUP_TABLE_COL].notna().any())
    )

    st.dataframe(
        shown, width='stretch', hide_index=True,
        height=500,
        column_config={
            "Замечание": st.column_config.TextColumn(width=480),
            "№ группы": st.column_config.NumberColumn(
                "№ группы",
                format="%g",
                width=90,
                help="Номер группы замечаний из Витрокад. "
                     "Пусто — замечание без группы.",
            ),
            "Витро": st.column_config.LinkColumn(
                "Витро",
                display_text="🔗 Открыть",
                width=90,
                help="Открыть замечание в Витро (подсветится на листе)",
            ),
            "Создано": st.column_config.DatetimeColumn(
                "Создано",
                format=_CREATED_FMT,
                timezone=_MSK_TZ,
                width=150,
                help="Дата и время постановки замечания (МСК)",
            ),
        },
    )
    if has_groups:
        st.caption(
            "Строки с одинаковым № группы подсвечены: это замечания одной "
            "группы (по номеру), даже если они на разных комплектах."
        )

    # Выгрузка: полный отфильтрованный список (не только 500 показанных строк).
    # Даты уходят в файл настоящими датами Excel — формат ячейки «ДД.ММ.ГГГГ ЧЧ:ММ».
    #
    # Файл формируется по кнопке: на 19 тыс. строк это ~8 секунд, а таблица
    # перерисовывается на каждое действие с фильтрами. Готовый файл держим в
    # session_state вместе с отпечатком среза, чтобы повторная перерисовка
    # не собирала его заново.
    #
    # Ошибка сборки НЕ должна выглядеть как «ничего не произошло»: при
    # `showErrorDetails = false` Streamlit молчит, и кнопка просто исчезает.
    # Поэтому причину показываем текстом, а подробности — в expander.
    export_sig = (
        sel, len(chart_df),
        int(chart_df["id"].sum()) if "id" in chart_df.columns else 0,
    )
    _XLSX_KEY = "authors_comments_xlsx"
    _ERR_KEY = "authors_comments_xlsx_error"

    if st.button(
        "📥 Подготовить выгрузку в Excel",
        key="authors_comments_prepare",
        help="В файл попадают все замечания по текущим фильтрам, "
             "а не только показанные строки.",
    ):
        try:
            with st.spinner("Формируем файл…"):
                st.session_state[_XLSX_KEY] = (
                    export_sig,
                    _export_rows_to_excel(_build_comments_view(chart_df)),
                )
            st.session_state.pop(_ERR_KEY, None)
        except Exception as exc:  # noqa: BLE001 — причину показываем владельцу
            st.session_state.pop(_XLSX_KEY, None)
            st.session_state[_ERR_KEY] = (
                f"{type(exc).__name__}: {exc}",
                traceback.format_exc(),
            )

    prepared = st.session_state.get(_XLSX_KEY)
    preparation_error = st.session_state.get(_ERR_KEY)

    if preparation_error:
        st.error(f"Не удалось собрать Excel: {preparation_error[0]}")
        with st.expander("Подробности"):
            st.code(preparation_error[1])

    # Кнопка скачивания показывается ВСЕГДА, если файл собран: раньше показ
    # был завязан на совпадение отпечатка среза, и при любом пересчёте фильтра
    # кнопка исчезала — со стороны это выглядело как «выгрузка не работает».
    # Устаревание отпечатка теперь только подписью, а не условием показа.
    if prepared:
        file_name = export_filename("Все замечания")
        data = prepared[1]
        st.download_button(
            "⬇️ Скачать Excel",
            data=data,
            file_name=file_name,
            mime="application/vnd.openxmlformats-officedocument."
                 "spreadsheetml.sheet",
            width='stretch',
            key="authors_comments_export",
        )
        # Дублируем факт сборки текстом: если браузер молча блокирует
        # скачивание, владелец всё равно видит, что файл готов.
        st.caption(
            f"Файл готов: `{file_name}` · {len(data) / (1024 * 1024):.1f} МБ"
        )
        if prepared[0] != export_sig:
            st.caption(
                "⚠️ Файл собран для предыдущего среза — нажмите "
                "«📥 Подготовить выгрузку в Excel», чтобы получить актуальный."
            )


# ---------------------------------------------------------------------------
#  Ждут заказчика — редактор категорий
# ---------------------------------------------------------------------------
@versioned_cache(3600)
def _load_waiting_review(disciplines=None, kits=None,
                          sections=None, authors=None,
                          block_codes=None, marka: str = "") -> pd.DataFrame:
    df = _load_all_categorized()
    if df.empty:
        return df

    df = df[df["holder"] == "customer"].copy()
    if df.empty:
        return df

    if disciplines:
        df = df[df["discipline"].isin(disciplines)]
    if sections:
        df = df[df["section"].isin(sections)]
    if kits:
        df = df[df["complex"].isin(kits)]
    if authors:
        df = df[df["author"].isin(authors)]
    if block_codes:
        df = _filter_by_blocks(df, tuple(block_codes))
    if marka:
        df = _filter_by_marka(df, marka)

    df = df.copy()
    df["fix_date"] = df["fix_date"].fillna("")
    df["days_waiting"] = df["days_waiting_customer"]

    return df


def _render_waiting_review():
    st.markdown("### 🔵 Ответ дан, ожидают рассмотрения заказчика")
    st.caption(
        "Замечания в статусе **«Выполнено»**. АТП ТЛП ответил — ждём "
        "решения заказчика. Категорию можно поставить или изменить. "
        "Без замечаний к листам A и к аннулированным."
    )

    _df_for_authors = _load_waiting_review()
    if not _df_for_authors.empty:
        _authors = sorted(
            _df_for_authors["author"].dropna().unique().tolist()
        )
    else:
        _authors = []

    def _wait_extra_row():
        c4 = st.columns(1)[0]
        with c4:
            sel_author_labels = st.multiselect(
                "Автор (заказчик)", options=_authors,
                placeholder="Все авторы", key="wait_author",
            )
        return {"author": tuple(sel_author_labels)}

    # Единый стандарт фильтров (как в Сводке) + автор в 3-м ряду
    flt = render_standard_filters(
        key_prefix="wait_",
        expander_label="🎛 Фильтры",
        expanded=False,
        show_remark_status=False,
        show_sheet_status=False,
        extra_row=_wait_extra_row,
    )
    sel_author = list(flt["extra"].get("author", ()))

    df = _load_waiting_review(
        disciplines=flt["disc"] or None,
        kits=flt["kits"] or None,
        sections=flt["section"] or None,
        authors=sel_author or None,
        block_codes=flt["block_codes"] or None,
        marka=flt["marka"],
    )

    if df.empty:
        st.success("🎉 Нет замечаний, ожидающих рассмотрения заказчика.")
        return

    buckets_order = ["≤10", "10–30", "30–90", ">90"]
    counts = {b: int((df["customer_bucket"] == b).sum())
              for b in buckets_order}

    n_in_time = counts["≤10"]
    n_overdue = counts["10–30"] + counts["30–90"] + counts[">90"]
    n_total = n_in_time + n_overdue

    st.markdown("##### 📊 Классификация")

    st.markdown("**🔵 Заказчик должен рассмотреть**")
    st.caption(
        "Мы ответили (статус «Выполнено»), но заказчик ещё не "
        "рассмотрел. Это **его** зона ответственности."
    )
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric(
        "🟢 срок не превышен", f"{n_in_time:,}".replace(",", " "),
        help="Заказчик ещё в пределах 10 рабочих дней.",
    )
    c2.metric(
        "🟡 10–30 р.д.", f"{counts['10–30']:,}".replace(",", " "),
        help="Недавно вышли за SLA.",
    )
    c3.metric(
        "🟠 30–90 р.д.", f"{counts['30–90']:,}".replace(",", " "),
        help="Значительное ожидание — нужен письменный запрос.",
    )
    c4.metric(
        "🔴 >90 р.д.", f"{counts['>90']:,}".replace(",", " "),
        help="Критическое ожидание — эскалация руководству.",
    )
    c5.metric(
        "📊 Итого ждут рассмотрения",
        f"{n_total:,}".replace(",", " "),
        help="Сумма всех замечаний, ожидающих рассмотрения заказчиком.",
    )

    st.divider()

    st.markdown(f"##### 📋 Список ({len(df):,})".replace(",", " "))

    df["category"] = df["category"].map(_CAT_PREFIX_MAP).fillna(df["category"])

    bucket_priority = {">90": 0, "30–90": 1, "10–30": 2, "≤10": 3}
    df["_sort"] = df["customer_bucket"].map(bucket_priority)
    df = df.sort_values(["_sort", "days_waiting"],
                         ascending=[True, False]).drop(columns=["_sort"])

    display_cols = [
        "id", "customer_bucket", "doc_status",
        "discipline", "complex", "sheet",
        "comment", "author", "fix_date", "days_waiting",
        "category", "category_user", "category_date",
        "category_version",
    ]
    display_cols = [c for c in display_cols if c in df.columns]
    view = df[display_cols].copy()

    # Даты — настоящий datetime в МСК (как в «Все замечания»), а не ISO-текст:
    #   * `fix_date` («Наш ответ») в БД в UTC → переводим на +3;
    #   * `category_date` («Когда») пишет `time_utils.msk_now_str()` — это
    #     УЖЕ московское время, повторный сдвиг уехал бы на 3 часа вперёд,
    #     поэтому идём «МСК-путём» (`already_msk=True`) — без пересчёта.
    if "fix_date" in view.columns:
        view["fix_date"] = db_to_msk(view["fix_date"])
    if "category_date" in view.columns:
        view["category_date"] = db_to_msk(view["category_date"],
                                          already_msk=True)

    MAX_ROWS = 500
    view_limited = view.head(MAX_ROWS)

    if len(view) > MAX_ROWS:
        st.caption(
            f"Показаны первые **{MAX_ROWS}** из **{len(view):,}** строк."
            .replace(",", " ")
        )

    # Редактор категорий: данные — через общую функцию зебры
    # (`groups.zebra_editor` → `zebra_only`, цвета только в groups.py).
    # Streamlit 1.64 применяет стили pandas.Styler в st.data_editor только
    # к НЕредактируемым колонкам (см. докстринг st.data_editor), поэтому
    # на колонке «Категория» полоски обрываются — осознанное ограничение.
    # Откат — одна строка: `ZEBRA_IN_EDITORS = False` в vitro/groups.py.
    edited = st.data_editor(
        groups.zebra_editor(view_limited),
        column_config={
            "id": st.column_config.NumberColumn(
                "ID", disabled=True, width=80),
            "customer_bucket": st.column_config.TextColumn(
                "Бакет ожидания", disabled=True, width=140),
            "discipline": st.column_config.TextColumn(
                "Дисц.", disabled=True, width=100),
            "complex": st.column_config.TextColumn(
                "Комплект", disabled=True, width=240),
            "sheet": st.column_config.TextColumn(
                "Лист", disabled=True, width=180),
            "doc_status": st.column_config.TextColumn(
                "Статус листа", disabled=True, width=120),
            "comment": st.column_config.TextColumn(
                "Замечание", disabled=True, width=520),
            "author": st.column_config.TextColumn(
                "Автор", disabled=True, width=170),
            "fix_date": st.column_config.DatetimeColumn(
                "Наш ответ", disabled=True, width=150,
                format=_CREATED_FMT, timezone=_MSK_TZ,
                help="Дата и время нашего ответа (МСК)"),
            "days_waiting": st.column_config.NumberColumn(
                "Ждём (р.д.)", disabled=True, width=100),
            "category": st.column_config.SelectboxColumn(
                "Категория", options=CAT_OPTIONS_DISPLAY,
                required=False, width=200),
            "category_user": st.column_config.TextColumn(
                "Кто", disabled=True, width=110),
            "category_date": st.column_config.DatetimeColumn(
                "Когда", disabled=True, width=150,
                format=_CREATED_FMT, timezone=_MSK_TZ,
                help="Дата и время разметки категории (МСК)"),
            "category_version": None,
        },
        disabled=["id", "customer_bucket", "discipline", "complex", "sheet",
                  "comment", "author", "fix_date", "days_waiting",
                  "category_user", "category_date"],
        hide_index=True,
        width='stretch',
        height=600,
        key="waiting_review_editor",
    )

    col_save, _ = st.columns([1, 3])

    with col_save:
        if st.button("💾 Сохранить изменения", type="primary",
                      width='stretch', key="wait_save"):
            user = ensure_user()
            if user is None:
                st.warning("⚠️ Введите имя в диалоге, чтобы сохранить изменения.")
                return

            saved, conflicts = 0, []

            df_by_id = df.set_index("id", drop=False)

            for _, row in edited.iterrows():
                row_id = int(row["id"])
                if row_id not in df_by_id.index:
                    continue
                orig = df_by_id.loc[row_id]
                new_cat_display = (None if pd.isna(row["category"])
                                    else str(row["category"]))
                new_cat = (_strip_prefix(new_cat_display)
                            if new_cat_display else None)
                old_cat_display = (None if pd.isna(orig["category"])
                                    else str(orig["category"]))
                old_cat = (_strip_prefix(old_cat_display)
                            if old_cat_display else None)

                if new_cat == old_cat:
                    continue
                if new_cat is None:
                    new_cat = ""

                ok, msg = update_category_safe(
                    int(row["id"]), new_cat, user=user,
                    expected_version=int(orig["category_version"] or 0),
                )
                if ok:
                    saved += 1
                else:
                    conflicts.append(f"ID {row['id']}: {msg}")

            if saved:
                st.success(f"✅ Сохранено: {saved} строк(и)")
                _load_waiting_review.clear()
                st.rerun()
            if conflicts:
                st.warning("⚠️ Конфликты:")
                for c in conflicts[:20]:
                    st.write(f"- {c}")


# ---------------------------------------------------------------------------
#  Готовы к переводу в А
# ---------------------------------------------------------------------------
def _sheet_code(leaf) -> str:
    """Шифр листа: имя файла документа без расширения (documents.leaf)."""
    if leaf is None or (isinstance(leaf, float) and pd.isna(leaf)):
        return ""
    s = str(leaf).strip()
    for ext in (".pdf", ".PDF", ".dwg", ".DWG"):
        if s.endswith(ext):
            return s[: -len(ext)]
    return s


def _fmt_dt(value) -> str:
    """ISO 8601 из базы (UTC, суффикс Z отсекается) → «ДД.ММ.ГГГГ ЧЧ:ММ».

    Таймзону не конвертируем: показываем значение как в базе.
    Пустое значение → пустая строка.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    s = str(value).strip()
    if not s:
        return ""
    s = s.rstrip("Zz")
    try:
        return datetime.fromisoformat(s).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return s


# ---------------------------------------------------------------------------
#  Готовы к переводу в А
# ---------------------------------------------------------------------------
@versioned_cache(3600)
def _load_ready_for_a(
    disciplines: tuple = (),
    sections: tuple = (),
    kits: tuple = (),
    block_codes: tuple = (),
    marka: str = "",
) -> pd.DataFrame:
    """
    Листы-кандидаты на перевод в А (одна строка = один документ/лист):
    - Статус листа ∈ {B, C}
    - Есть хотя бы одно замечание
    - ВСЕ замечания листа ∈ {Закрыто, Аннулировано} (пробелы по краям игнорируются)
    """
    with get_conn() as conn:
        # Проверка закрытости — по КАЖДОМУ листу (документу).
        sql = """
            SELECT
                d.id AS doc_id,
                d.complex,
                d.leaf,
                d.discipline,
                d.name AS sheet_name,
                UPPER(d.status) AS doc_status,
                COUNT(c.id) AS n_total,
                SUM(CASE WHEN TRIM(c.status) IN ('Закрыто', 'Аннулировано')
                         THEN 1 ELSE 0 END) AS n_closed,
                MAX(c.created) AS last_status_change
            FROM documents d
            JOIN comments c ON c.doc_id = d.id
            WHERE UPPER(d.status) IN ('B', 'C')
              AND """ + exclusions.sql_keep_doc("d") + """
            GROUP BY d.id, d.complex, d.leaf, d.discipline, d.name, UPPER(d.status)
            HAVING COUNT(c.id) = SUM(CASE WHEN TRIM(c.status) IN ('Закрыто', 'Аннулировано')
                                          THEN 1 ELSE 0 END)
               AND COUNT(c.id) > 0
            ORDER BY d.discipline, d.complex, d.id
        """
        df = pd.read_sql(sql, conn)

    if df.empty:
        return df

    # Применяем фильтры
    if disciplines:
        df = df[df["discipline"].isin(disciplines)]
    if kits:
        df = df[df["complex"].isin(kits)]
    if block_codes:
        df = _filter_by_blocks(df, block_codes)
    if marka:
        df = _filter_by_marka(df, marka)
    if sections:
        with get_conn() as conn2:
            ph = ",".join("?" * len(sections))
            in_section = conn2.execute(
                f"SELECT DISTINCT complex FROM documents WHERE section IN ({ph})",
                tuple(sections)
            ).fetchall()
            section_kits = {r["complex"] for r in in_section}
            df = df[df["complex"].isin(section_kits)]

    return df


def _render_ready_for_a_filters_and_load(key_prefix: str):
    """Общие фильтры и загрузка кандидатов для двух подвкладок."""
    flt = render_standard_filters(
        key_prefix=key_prefix,
        expander_label="🎛 Фильтры",
        expanded=False,
        show_remark_status=False,
        show_sheet_status=False,
    )
    df = _load_ready_for_a(
        disciplines=flt["disc"] or None,
        kits=flt["kits"] or None,
        sections=flt["section"] or None,
        block_codes=flt["block_codes"] or None,
        marka=flt["marka"],
    )
    return df


def _render_ready_for_a():
    st.markdown("### ✅ Готовы к переводу в А")
    st.caption(
        "Листы со статусом B или C, по которым все замечания закрыты "
        "(\"Закрыто\" или \"Аннулировано\"), но лист ещё не переведён в А. "
        "Кандидаты на формальный перевод: замечания фактически не актуальны, "
        "осталось утверждение листа заказчиком."
    )

    df = _render_ready_for_a_filters_and_load("ready_a_")

    if df.empty:
        st.success("🎉 Нет кандидатов на перевод в А с учётом фильтров.")
        return

    # Карточки объёма (одна строка = один лист)
    n_sheets = len(df)
    n_comments = int(df["n_total"].sum())
    n_b = int((df["doc_status"] == "B").sum())
    n_c = int((df["doc_status"] == "C").sum())

    st.markdown("##### 📊 Объём")
    c1, c2, c3 = st.columns(3)
    c1.metric("Листов-кандидатов", f"{n_sheets:,}".replace(",", " "))
    c2.metric("Замечаний всего", f"{n_comments:,}".replace(",", " "))
    c3.metric("Листов B / листов C", f"{n_b} / {n_c}")

    # Таблица
    st.markdown(f"##### 📋 Список ({n_sheets:,})")

    display = df.copy()
    display["discipline"] = display["discipline"].apply(
        lambda c: f"{c} — {discipline_name(c)}" if c else ""
    )
    display["leaf"] = display["leaf"].apply(_sheet_code)
    display["last_status_change"] = display["last_status_change"].apply(_fmt_dt)
    display = display.rename(columns={
        "complex": "Шифр комплекта",
        "leaf": "Шифр листа",
        "sheet_name": "Название",
        "discipline": "Дисциплина",
        "doc_status": "Статус листа",
        "n_total": "Всего замечаний",
        "n_closed": "Закрыто/аннулировано",
        "last_status_change": "Последнее изменение",
    })
    display = display[[
        "Шифр комплекта", "Шифр листа", "Название", "Дисциплина", "Статус листа",
        "Всего замечаний", "Закрыто/аннулировано", "Последнее изменение",
    ]]

    st.dataframe(
        groups.zebra_only(display),
        width='stretch', hide_index=True, height=600,
        column_config={
            "Шифр комплекта": st.column_config.TextColumn(width=240),
            "Шифр листа": st.column_config.TextColumn(width=220),
            "Название": st.column_config.TextColumn(width=420),
            "Дисциплина": st.column_config.TextColumn(width=110),
            "Статус листа": st.column_config.TextColumn(width=120),
            "Всего замечаний": st.column_config.NumberColumn(width=110),
            "Закрыто/аннулировано": st.column_config.NumberColumn(width=130),
            "Последнее изменение": st.column_config.TextColumn(width=150),
        },
    )

    # Выгрузка в Excel
    st.download_button(
        "📥 Выгрузить в Excel",
        data=_export_rows_to_excel(display),
        file_name=export_filename("Готовы к переводу в A"),
        mime="application/vnd.openxmlformats-officedocument."
             "spreadsheetml.sheet",
        width='stretch',
        key="ready_a_export",
    )


# ---------------------------------------------------------------------------
#  К листам A и аннулированным
# ---------------------------------------------------------------------------
@versioned_cache(3600)
def _load_customer_a_annulled(disciplines=None, kits=None,
                                sections=None,
                                block_codes=None,
                                marka: str = "") -> pd.DataFrame:
    """
    Замечания к листам A и к аннулированным листам.
    holder IN ('customer_a', 'annulled').
    """
    df = _load_all_categorized()
    if df.empty:
        return df

    df = df[df["holder"].isin(["customer_a", "annulled"])].copy()
    if df.empty:
        return df

    if disciplines:
        df = df[df["discipline"].isin(disciplines)]
    if sections:
        df = df[df["section"].isin(sections)]
    if kits:
        df = df[df["complex"].isin(kits)]
    if block_codes:
        df = _filter_by_blocks(df, tuple(block_codes))
    if marka:
        df = _filter_by_marka(df, marka)

    return df


_CA_COLUMNS = {
    "_group": "Группа",
    "id": "ID",
    "complex": "Комплект",
    "sheet": "Лист",
    "comment": "Замечание",
    "status": "Статус замечания",
    "doc_status": "Статус листа",
    "author": "Автор",
    "created": "Создано",
    "fix_date": "Наш ответ",
}


def _build_ca_view(df: pd.DataFrame,
                    collapse: bool = True,
                    limit: int | None = 500) -> pd.DataFrame:
    """Собирает таблицу «К листам A и аннулированным».

    collapse=True — скрывает повторы Комплект+Лист (для показа).
    limit — обрезка строк (None — без обрезки, для выгрузки).
    """
    if df.empty:
        return pd.DataFrame()

    view = df

    sort_cols = [c for c in ("_group", "complex", "sheet") if c in view.columns]
    if sort_cols:
        view = view.sort_values(sort_cols, ascending=[True] * len(sort_cols))

    if collapse:
        view = _collapse_repeats(view, ["complex", "sheet"])
    if limit:
        view = view.head(limit)

    cols = [c for c in _CA_COLUMNS if c in view.columns]
    out = view[cols].copy()
    # Дата «Создано» — настоящий datetime в МСК (как в таблице «Все замечания»)
    if "created" in out.columns:
        out["created"] = _to_msk(out["created"])
    # «Наш ответ» (`fix_date`) — тоже UTC в БД: без пересчёта в таблице
    # висела ISO-строка `2025-04-02T09:04:45Z` (и в Excel — текстом).
    if "fix_date" in out.columns:
        out["fix_date"] = _to_msk(out["fix_date"])
    return out.rename(columns=_CA_COLUMNS)


@st.cache_data(ttl=3600, show_spinner=False, max_entries=4)
def _export_rows_to_excel(df: pd.DataFrame) -> bytes:
    """Формирует XLSX из готовой таблицы: заголовки, границы, автофильтр."""
    import numbers

    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    def _cell_value(v):
        if v is None or pd.isna(v):
            return ""
        if isinstance(v, pd.Timestamp):
            v = v.to_pydatetime()
        if isinstance(v, datetime):
            # Excel не хранит таймзоны: значение уже пересчитано в МСК,
            # поэтому снимаем только метку пояса — сами цифры не меняются.
            return v.replace(tzinfo=None) if v.tzinfo is not None else v
        if isinstance(v, numbers.Number) and not isinstance(v, complex):
            return v
        if isinstance(v, str):
            return v
        return str(v)

    buf = io.BytesIO()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Замечания"

    headers = [str(c) for c in df.columns]
    ws.append(headers)

    for row in df.itertuples(index=False, name=None):
        ws.append([_cell_value(v) for v in row])

    # Номера колонок с датой — чтобы задать им числовой формат Excel
    # (иначе дата попадёт в файл текстом и снова станет нечитаемой).
    date_cols = {
        i for i, dtype in enumerate(df.dtypes, start=1)
        if pd.api.types.is_datetime64_any_dtype(dtype)
    }

    width_map = {
        "Группа": 32,
        "Дисциплина": 12,
        "ID": 10,
        "№ группы": 11,
        "Комплект": 24,
        "Лист": 22,
        "Замечание": 70,
        "Витро": 12,
        "Статус замечания": 18,
        "Статус листа": 14,
        "Автор": 26,
        "Создано": 18,
        "Категория": 20,
        "Наш ответ": 14,
    }
    for c, name in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(c)].width = width_map.get(name, 16)

    for c in date_cols:
        for r in range(2, ws.max_row + 1):
            ws.cell(row=r, column=c).number_format = _CREATED_FMT

    header_fill = PatternFill(start_color="D6E4F0", end_color="D6E4F0",
                              fill_type="solid")
    thin = Side(style="thin", color="B0B0B0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center",
                                   wrapText=True)
        cell.border = border

    for r in range(2, ws.max_row + 1):
        for c in range(1, len(headers) + 1):
            ws.cell(row=r, column=c).border = border

    if "Замечание" in headers:
        col_idx = headers.index("Замечание") + 1
        for r in range(2, ws.max_row + 1):
            ws.cell(row=r, column=col_idx).alignment = Alignment(
                wrapText=True, vertical="top")

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = (
        f"A1:{get_column_letter(len(headers))}{ws.max_row}"
    )

    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def _render_customer_a_annulled():
    st.markdown("### 📄 Замечания к листам A и аннулированным")
    st.caption(
        "Листы A — утверждены, аннулированные — сняты заказчиком. "
        "Замечания фактически не актуальны, но формально не закрыты. "
        "Ожидаем снятия от заказчика."
    )

    # Единый стандарт фильтров (как в Сводке).
    flt = render_standard_filters(
        key_prefix="ca_",
        expander_label="🎛 Фильтры",
        expanded=False,
        show_remark_status=False,
        show_sheet_status=False,
    )

    df = _load_customer_a_annulled(
        disciplines=flt["disc"] or None,
        kits=flt["kits"] or None,
        sections=flt["section"] or None,
        block_codes=flt["block_codes"] or None,
        marka=flt["marka"],
    )

    if df.empty:
        st.success("🎉 Нет замечаний к листам A или аннулированным.")
        return

    # Группа
    df = df.copy()
    df["_group"] = df["holder"].map({
        "customer_a": "🟢 К листам A (утверждён)",
        "annulled":   "⚫ К аннулированным",
    })

    n_a = int((df["holder"] == "customer_a").sum())
    n_annul = int((df["holder"] == "annulled").sum())
    n_total = n_a + n_annul

    st.markdown("##### 📊 Объём")

    c1, c2, c3 = st.columns(3)
    c1.metric(
        "🟢 К листам A (утверждён)", f"{n_a:,}".replace(",", " "),
        help="Лист утверждён — заказчик должен снять замечания.",
    )
    c2.metric(
        "⚫ К аннулированным", f"{n_annul:,}".replace(",", " "),
        help="Лист аннулирован — заказчик должен снять замечания.",
    )
    c3.metric(
        "📊 Итого", f"{n_total:,}".replace(",", " "),
        help="Суммарно замечаний к листам A и аннулированным.",
    )

    st.divider()

    # Фильтр по группе
    st.markdown(f"##### 📋 Список ({len(df):,})".replace(",", " "))

    c1, c2, c3 = st.columns(3)
    with c1:
        sel_group = st.multiselect(
            "Группа",
            options=["🟢 К листам A (утверждён)",
                     "⚫ К аннулированным"],
            placeholder="Все", key="ca_group",
        )
    with c2:
        sel_status = st.multiselect(
            "Статус замечания",
            options=["Новое", "Принято в работу",
                     "Не принято", "К обсуждению", "Выполнено"],
            placeholder="Все", key="ca_status",
        )
    with c3:
        sel_sheet_status = st.multiselect(
            "Статус листа",
            options=["A", "B", "C", "И", "АННУЛИРОВАНО"],
            placeholder="Все", key="ca_sheet_status",
        )

    filtered = df.copy()
    if sel_group:
        filtered = filtered[filtered["_group"].isin(sel_group)]
    if sel_status:
        filtered = filtered[filtered["status"].isin(sel_status)]
    if sel_sheet_status:
        ds_upper = filtered["doc_status"].astype(str).str.strip().str.upper()
        filtered = filtered[ds_upper.isin(sel_sheet_status)]

    if filtered.empty:
        st.warning("По фильтрам нет замечаний.")
        return

    # Таблица для показа: свёртка повторов + обрезка до 500 строк
    table = _build_ca_view(filtered)

    st.caption(
        f"Показано: **{len(table):,}** из **{len(filtered):,}**."
        .replace(",", " ")
    )

    # Выгрузка: полный отфильтрованный список, без свёртки и обрезки
    st.download_button(
        "📥 Выгрузить в Excel",
        data=_export_rows_to_excel(
            _build_ca_view(filtered, collapse=False, limit=None)
        ),
        file_name=export_filename("Листы A и аннулированные"),
        mime="application/vnd.openxmlformats-officedocument."
             "spreadsheetml.sheet",
        width='stretch',
        key="ca_export",
    )

    st.dataframe(
        groups.zebra_only(table),
        width='stretch', hide_index=True, height=600,
        column_config={
            "Группа": st.column_config.TextColumn(width=160),
            "ID": st.column_config.NumberColumn(width=80),
            "Комплект": st.column_config.TextColumn(width=240),
            "Лист": st.column_config.TextColumn(width=180),
            "Замечание": st.column_config.TextColumn(width=480),
            "Статус замечания": st.column_config.TextColumn(width=140),
            "Статус листа": st.column_config.TextColumn(width=120),
            "Автор": st.column_config.TextColumn(width=170),
            "Создано": st.column_config.DatetimeColumn(
                "Создано", format=_CREATED_FMT, timezone=_MSK_TZ, width=150,
            ),
            "Наш ответ": st.column_config.DatetimeColumn(
                "Наш ответ", format=_CREATED_FMT, timezone=_MSK_TZ,
                width=150, help="Дата и время нашего ответа (МСК)",
            ),
        },
    )


# ---------------------------------------------------------------------------
#  Точка входа
# ---------------------------------------------------------------------------
def _render_analytics_tab():
    # Единый стандарт фильтров (как в Сводке):
    # ряд 1 — Дисциплина → Раздел → Расположение → Комплект → Марка,
    # ряд 2 — Статус замечания + Статус листа.
    flt = render_standard_filters(key_prefix="authors_")

    disc_t = flt["disc"]
    sect_t = flt["section"]
    kit_t = flt["kits"]
    block_codes = flt["block_codes"]
    sheet_groups_t = flt["sheet_groups"]
    remark_statuses_t = flt["remark_statuses"]
    marka_t = flt["marka"]

    df_all = _load_all_categorized()
    df_all = _filter_by_hierarchy(df_all, disc_t, sect_t, kit_t,
                                   sheet_groups_t, remark_statuses_t,
                                   marka_t, block_codes)

    # «№ группы» (требование владельца): отдельный идентификатор рядом с ID.
    # Показываем РЕАЛЬНЫЙ номер группы из Витрокад (1, 2, 1.5…) и фильтруем
    # по нему; одинаковый номер в разных комплектах — одна группа.
    df_all = _with_group_num(df_all)
    group_opts = groups.group_options(df_all)

    # Список групп зависит от среза: старый выбор, которого больше нет,
    # сбрасываем до отрисовки виджета.
    _stale_group = st.session_state.get("authors_group")
    if _stale_group:
        st.session_state["authors_group"] = [
            v for v in _stale_group if v in group_opts
        ]

    sel_group = st.multiselect(
        "№ группы замечаний",
        options=group_opts,
        format_func=groups.group_label,
        placeholder="Все группы",
        key="authors_group",
        help="Номер группы из Витрокад: 1, 2, 1.5… Пункт «— Без группы —» — "
             "замечания без группы. Выбор показывает ВСЕ замечания этого "
             "номера, в том числе на разных комплектах.",
    )
    if sel_group:
        df_all = groups.filter_by_group(df_all, tuple(sel_group))

    # Пустая база → DataFrame без колонок; обращение к "holder" падало
    if df_all.empty:
        _render_kpi(df_all, df_all)
        df = _load_authors(disc_t, sect_t, kit_t, sheet_groups_t,
                           remark_statuses_t, marka_t, block_codes,
                           tuple(sel_group))
        st.info("Нет данных по авторам с учётом фильтров.")
        return
    df_ours = df_all[df_all["holder"] == "ours"]

    _render_kpi(df_all, df_ours)

    df = _load_authors(disc_t, sect_t, kit_t, sheet_groups_t,
                        remark_statuses_t, marka_t, block_codes,
                        tuple(sel_group))
    if df.empty:
        st.info("Нет данных по авторам с учётом фильтров.")
        return

    st.divider()
    _render_authors_table(df)
    st.divider()
    _render_drilldown(df, df_ours)


@st.cache_data(ttl=3600, show_spinner=False)
def _load_closed_comments_for_doc(doc_id: int) -> pd.DataFrame:
    """Закрытые и аннулированные замечания одного листа (по doc_id)."""
    with get_conn() as conn:
        return pd.read_sql(
            """
            SELECT
                d.complex AS complex,
                d.leaf AS leaf,
                d.name AS sheet_name,
                TRIM(c.status) AS comment_status,
                c.comment AS comment_text,
                c.created AS changed_at
            FROM comments c
            JOIN documents d ON d.id = c.doc_id
            WHERE c.doc_id = ?
              AND TRIM(c.status) IN ('Закрыто', 'Аннулировано')
            ORDER BY c.created, c.id
            """,
            conn,
            params=(int(doc_id),),
        )


def _render_closed_comments_registry(df_sheets: pd.DataFrame):
    """Реестр закрытых/аннулированных замечаний по выбранному листу."""
    st.markdown("### 🗂 Закрытые и аннулированные замечания")
    st.caption(
        "Реестр замечаний по каждому листу-кандидату: статус «Закрыто» или "
        "«Аннулировано». Выберите лист — таблица покажет его замечания."
    )

    if df_sheets.empty:
        st.info("Нет листов-кандидатов с учётом фильтров.")
        return

    labels = {
        int(r.doc_id): f"{r.complex} — {r.sheet_name or '(без названия)'} "
                       f"({r.doc_status})"
        for r in df_sheets.itertuples(index=False)
    }
    doc_ids = list(labels.keys())

    doc_id = st.selectbox(
        "Лист",
        options=doc_ids,
        format_func=lambda i: labels[i],
        index=0,
        key="closed_reg_sheet",
    )

    reg = _load_closed_comments_for_doc(doc_id)
    if reg.empty:
        st.info("У выбранного листа нет закрытых или аннулированных замечаний.")
        return

    st.markdown(f"##### 📋 Замечания ({len(reg):,})")

    reg = reg.copy()
    reg["leaf"] = reg["leaf"].apply(_sheet_code)
    reg["changed_at"] = reg["changed_at"].apply(_fmt_dt)
    display = reg.rename(columns={
        "complex": "Шифр комплекта",
        "leaf": "Шифр листа",
        "sheet_name": "Название",
        "comment_status": "Статус замечания",
        "comment_text": "Текст замечания",
        "changed_at": "Дата изменения",
    })
    display = display[[
        "Шифр комплекта", "Шифр листа", "Название", "Статус замечания",
        "Текст замечания", "Дата изменения",
    ]]

    st.dataframe(
        groups.zebra_only(display),
        width='stretch', hide_index=True, height=500,
        column_config={
            "Шифр комплекта": st.column_config.TextColumn(width=240),
            "Шифр листа": st.column_config.TextColumn(width=220),
            "Название": st.column_config.TextColumn(width=400),
            "Статус замечания": st.column_config.TextColumn(width=150),
            "Текст замечания": st.column_config.TextColumn(width=480),
            "Дата изменения": st.column_config.TextColumn(width=130),
        },
    )

    st.download_button(
        "📥 Выгрузить в Excel",
        data=_export_rows_to_excel(display),
        file_name=export_filename("Закрытые замечания"),
        mime="application/vnd.openxmlformats-officedocument."
             "spreadsheetml.sheet",
        width='stretch',
        key="closed_reg_export",
    )


def render():
    st.header("👤 Авторы замечаний")
    st.caption(
        "Аналитика по инженерам заказчика: сколько выдают, "
        "как быстро рассматривают наши ответы."
    )

    tab_analytics, tab_waiting, tab_a_annulled, tab_ready_a, tab_closed_reg = st.tabs([
        "📊 Аналитика авторов",
        "🔵 Ждут заказчика",
        "📄 К листам A и аннулированным",
        "✅ Готовы к переводу в А",
        "🗂 Закрытые и аннулированные замечания",
    ])

    with tab_analytics:
        _render_analytics_tab()
    with tab_waiting:
        _render_waiting_review()
    with tab_a_annulled:
        _render_customer_a_annulled()
    with tab_ready_a:
        _render_ready_for_a()
    with tab_closed_reg:
        _render_closed_comments_registry(
            _render_ready_for_a_filters_and_load("closed_reg_")
        )
