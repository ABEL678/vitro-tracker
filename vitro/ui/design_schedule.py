# vitro/ui/design_schedule.py
"""
📅 График проектирования — диаграмма Ганта и таблица основных комплектов.

Структура вкладки (сверху вниз):
  1. Заголовок «📅 График проектирования» + подпись об источнике данных.
  2. Фильтры: мультиселекты «Дисциплина», «Раздел», «Здание» (значения —
     из загруженного среза; пусто = все) и строка поиска по шифру /
     наименованию (вхождение без учёта регистра). Ключи виджетов — с
     префиксом `ds_`, чтобы не совпадать с ключами других вкладок.
  3. Диаграмма Ганта (над таблицей) — `build_gantt()`:
       • строка = комплект из отфильтрованного среза;
       • полоса — от самой ранней до самой поздней плановой даты его
         чертежей (`plan_drawings.planned_date`); комплект с одной
         датой получает полосу минимальной видимой длины (1 день);
       • ромбик — «Срок готовности» комплекта (`plan_kits.due_date`),
         отдельный трейс;
       • цвет полосы — дисциплина (один цвет на дисциплину, легенда
         по дисциплинам; раскладка цветов — `discipline_colors()`);
       • строки сгруппированы по зданиям (порядок `BLOCK_OPTIONS`,
         пустое/неизвестное здание — в конце), внутри — по шифру.
     Комплекты без плановых дат на график не попадают (в таблице
     остаются). Высота — ~24 px на строку + 160, не выше 1200:
     при большом числе комплектов показываются первые N строк и
     подпись «Показаны первые N из M — сузьте фильтры».
  4. Таблица (`st.dataframe`, не редактор) из пяти колонок строго в
     порядке `SCHEDULE_COLUMNS`:
       «Шифр РД», «Дисциплина», «Раздел», «Здание»,
       «Наименование основного комплекта».
  5. Кнопка «📥 Выгрузить в Excel» — отфильтрованная таблица в её
     итоговом порядке колонок (русские заголовки), имя файла — только
     через `vitro/ui/_utils.py::export_filename`.

«Здание»: отдельного столбца в `plan_kits` нет. Значение вычисляется из
шифра комплекта — 4-й блок (`_extract_4th_block`) и общий справочник
`BLOCK_OPTIONS` в `vitro/ui/_filters.py` (та же логика, что у фильтра
«Расположение»). Обратное преобразование «код блока → подпись» живёт
там же — `block_label_from_code()`; здесь своей копии словаря нет.
Неизвестный или пустой блок → пустая строка.

Пустой `plan_kits` (ведомость ещё не загружена): понятное сообщение,
таблицы и кнопки выгрузки нет, исключений не поднимаем. Ведомость есть,
но ни у одного чертежа отфильтрованного среза нет плановой даты —
сообщение `NO_DATES_MESSAGE`, график не рисуется, таблица остаётся.
"""

from __future__ import annotations

import io
from datetime import date, datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from vitro import groups
from vitro.sqlite_db import load_plan_drawings, load_plan_kits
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

# Сообщение, когда ведомость есть, но плановых дат чертежей нет.
NO_DATES_MESSAGE = ("Нет плановых дат — заполните “Плановую дату” "
                    "в ведомости чертежей")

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
KEY_GANTT = "ds_gantt"

# ---------------------------------------------------------------------------
#  Диаграмма Ганта — константы
# ---------------------------------------------------------------------------
# Высота графика: ~24 px на строку + запас 160, но не выше 1200.
GANTT_ROW_PX = 24
GANTT_BASE_PX = 160
GANTT_MAX_HEIGHT = 1200
# Сколько строк (включая строки-заголовки зданий) влезает в предел высоты.
GANTT_MAX_ROWS = (GANTT_MAX_HEIGHT - GANTT_BASE_PX) // GANTT_ROW_PX

# Палитра дисциплин: один цвет на дисциплину, порядок цветов устойчив
# (дисциплины сортируются по названию перед раскраской).
DISCIPLINE_PALETTE = [
    "#4E79A7", "#F28E2B", "#59A14F", "#E15759", "#B07AA1",
    "#76B7B2", "#EDC948", "#FF9DA7", "#9C755F", "#BAB0AC",
    "#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD",
    "#8C564B", "#E377C2", "#7F7F7F", "#BCBD22", "#17BECF",
    "#AEC7E8", "#FFBB78", "#98DF8A", "#FF9896",
]
# Дисциплина не заполнена / пустая.
DISCIPLINE_UNKNOWN = "Без дисциплины"
# Служебный ключ в color_map для пустой дисциплины.
NO_DISCIPLINE = ""
# Цвет ромбика «Срок готовности» и его контур.
DUE_COLOR = "#E53935"
DUE_LINE_COLOR = "#8E0000"
# Цвет подписей зданий-заголовков.
BUILDING_HEADER_COLOR = "#1F4E78"
# Заголовок для комплектов без здания (пустой/неизвестный 4-й блок).
NO_BUILDING_HEADER = "Без здания"
# Подпись строки-заголовка здания: префикс, чтобы не совпасть с шифром.
BUILDING_HEADER_PREFIX = "▸ "

# Один день в миллисекундах: на оси дат Plotly длина бара `x` задаётся
# в миллисекундах (так же считает свой `px.timeline`). «Длительность
# в днях» храним в данных строки, а в трейс отдаём дни × этот множитель.
MS_PER_DAY = 86_400_000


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
#  Диаграмма Ганта — данные
# ---------------------------------------------------------------------------
# Колонки строки Ганта (одна строка = один комплект с плановыми датами).
GANTT_COLUMNS = [
    "code", "name", "discipline", "building",
    "start", "end", "due", "sheets", "plan_status",
]


def _parse_date(value) -> date | None:
    """ISO-строка «YYYY-MM-DD» (или date/Timestamp) → date; иначе None.

    Пустое значение, мусор и «nan»/«None» дают None — без исключений.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _fmt_day(value: date | None) -> str:
    """date → «ДД.ММ.ГГГГ» (как в остальных таблицах проекта)."""
    return value.strftime("%d.%m.%Y") if value else "—"


def _building_rank(building: str) -> int:
    """Место здания в порядке BLOCK_OPTIONS; неизвестное/пустое — в конце."""
    labels = list(BLOCK_OPTIONS)
    return labels.index(building) if building in labels else len(labels)


def gantt_rows(kits: pd.DataFrame,
               drawings: pd.DataFrame) -> pd.DataFrame:
    """Срез комплектов + ведомость чертежей → строки диаграммы Ганта.

    Для каждого комплекта из среза:
      start / end — самая ранняя / самая поздняя плановая дата его
                    чертежей (по `planned_date`; пустые и нечитаемые
                    значения пропускаются);
      due         — срок готовности комплекта (`due_date`) или None;
      sheets      — количество чертежей (строк ведомости) комплекта;
      building    — здание из 4-го блока шифра (общий справочник).

    Комплект без единой плановой даты в результат не попадает (в таблице
    вкладки он остаётся). Порядок строк: по зданию (порядок BLOCK_OPTIONS,
    пустое/неизвестное — в конце), внутри — по шифру комплекта.
    Пустой срез / None → пустая таблица с колонками GANTT_COLUMNS.
    """
    if kits is None or len(kits) == 0:
        return pd.DataFrame(columns=GANTT_COLUMNS)

    # Чертежи: промежуток дат и число строк по каждому шифру.
    spans: dict[str, list] = {}
    counts: dict[str, int] = {}
    if drawings is not None and len(drawings) > 0:
        kit_col = drawings["kit_code"].tolist() if "kit_code" in drawings.columns else []
        date_col = (drawings["planned_date"].tolist()
                    if "planned_date" in drawings.columns else [])
        for raw_code, raw_date in zip(kit_col, date_col):
            code = _cell(raw_code)
            if not code:
                continue
            counts[code] = counts.get(code, 0) + 1
            day = _parse_date(raw_date)
            if day is None:
                continue
            if code in spans:
                if day < spans[code][0]:
                    spans[code][0] = day
                if day > spans[code][1]:
                    spans[code][1] = day
            else:
                spans[code] = [day, day]

    rows = []
    for record in kits.to_dict("records"):
        code = _cell(record.get("code"))
        if code not in spans:
            continue
        rows.append({
            "code": code,
            "name": _cell(record.get("name")),
            "discipline": _cell(record.get("discipline")),
            "building": block_label_from_code(code),
            "start": spans[code][0],
            "end": spans[code][1],
            "due": _parse_date(record.get("due_date")),
            "sheets": counts.get(code, 0),
            "plan_status": _cell(record.get("plan_status")),
        })

    if not rows:
        return pd.DataFrame(columns=GANTT_COLUMNS)
    frame = pd.DataFrame(rows, columns=GANTT_COLUMNS)
    frame["_rank"] = [_building_rank(b) for b in frame["building"]]
    frame = frame.sort_values(
        ["_rank", "building", "code"], kind="stable"
    ).drop(columns="_rank").reset_index(drop=True)
    return frame


def gantt_groups(rows: pd.DataFrame) -> list[tuple[str, list[dict]]]:
    """Строки Ганта → группы по зданиям в их итоговом порядке.

    Возвращает список (подпись здания, [записи комплектов]); пустое
    здание — группа «Без здания» в конце. Порядок групп и строк внутри
    групп берётся из уже отсортированных `rows` (gantt_rows).
    """
    groups_out: list[tuple[str, list[dict]]] = []
    if rows is None or len(rows) == 0:
        return groups_out
    current: str | None = None
    for record in rows.to_dict("records"):
        building = _cell(record.get("building"))
        if current is None or building != current:
            current = building
            groups_out.append((building or NO_BUILDING_HEADER, []))
        groups_out[-1][1].append(record)
    return groups_out


# ---------------------------------------------------------------------------
#  Диаграмма Ганта — цвета дисциплин
# ---------------------------------------------------------------------------
def discipline_colors(disciplines) -> dict[str, str]:
    """Дисциплины → устойчивый цвет: один цвет на дисциплину.

    Порядок цветов — по отсортированным названиям дисциплин, поэтому
    один и тот же набор дисциплин всегда получает одну и ту же
    раскладку. Пустая дисциплина — отдельный нейтральный цвет
    (ключ NO_DISCIPLINE); если дисциплин больше, чем цветов, палитра
    зацикливается.
    """
    names = sorted({_cell(d) for d in (disciplines or []) if _cell(d)})
    colors = {name: DISCIPLINE_PALETTE[i % len(DISCIPLINE_PALETTE)]
              for i, name in enumerate(names)}
    colors[NO_DISCIPLINE] = DISCIPLINE_PALETTE[-1] if not names else "#BAB0AC"
    return colors


def _color_lookup(disciplines, color_map: dict | None = None) -> dict[str, str]:
    """Цвета для дисциплин среза: раскладка по всему набору + color_map.

    `color_map` (например, цвета дисциплин всей ведомости) главнее
    локальной раскладки — тогда при смене фильтра цвета не «прыгают».
    """
    names = list(disciplines)
    lookup = discipline_colors(names)
    if color_map:
        for raw, color in color_map.items():
            lookup[_cell(raw)] = color
    return lookup


# ---------------------------------------------------------------------------
#  Диаграмма Ганта — построение
# ---------------------------------------------------------------------------
# Шаблон подсказки полосы (customdata строки).
BAR_HOVER_TEMPLATE = (
    "<b>%{y}</b><br>"
    "Наименование: %{customdata[0]}<br>"
    "Дисциплина: %{customdata[1]}<br>"
    "Здание: %{customdata[2]}<br>"
    "Чертежей: %{customdata[3]}<br>"
    "Плановая дата: %{customdata[4]}<br>"
    "Срок готовности: %{customdata[5]}<br>"
    "Статус плана: %{customdata[6]}"
    "<extra></extra>"
)

# Шаблон подсказки ромбика «Срок готовности».
DUE_HOVER_TEMPLATE = (
    "<b>%{y}</b><br>"
    "Срок готовности: %{customdata[0]}<br>"
    "Наименование: %{customdata[1]}<br>"
    "Здание: %{customdata[2]}<br>"
    "Плановая дата: %{customdata[3]}<br>"
    "Статус плана: %{customdata[4]}"
    "<extra></extra>"
)


def _plan_dates_text(record: dict) -> str:
    """«с 10.01.2027 по 20.01.2027» или один день."""
    start = record.get("start")
    end = record.get("end")
    if start and end and start != end:
        return f"с {_fmt_day(start)} по {_fmt_day(end)}"
    return _fmt_day(start)


def _row_customdata(record: dict) -> list:
    """customdata полосы — поля подсказки (по порядку BAR_HOVER_TEMPLATE)."""
    return [
        record.get("name") or "—",
        record.get("discipline") or DISCIPLINE_UNKNOWN,
        record.get("building") or NO_BUILDING_HEADER,
        int(record.get("sheets") or 0),
        _plan_dates_text(record),
        _fmt_day(record.get("due")),
        record.get("plan_status") or "—",
    ]


def _legend_title(discipline: str) -> str:
    """Подпись дисциплины в легенде."""
    return discipline or DISCIPLINE_UNKNOWN


def build_gantt(kits: pd.DataFrame,
                drawings: pd.DataFrame,
                color_map: dict | None = None,
                max_rows: int | None = None) -> go.Figure:
    """Срез комплектов + чертежи → фигура Plotly «Диаграмма Ганта».

    Трейсы: по одному горизонтальному `go.Bar` на дисциплину (бары:
    `base` — начало, `x` — длительность; `y` — шифр комплекта) плюс
    последний трейс — ромбики «Срок готовности» (`go.Scatter`,
    `symbol="diamond"`). Строки сгруппированы по зданиям, подписи зданий —
    аннотации в начале группы; порядок строк задан явной
    `categoryorder="array"` (сверху вниз — как в `gantt_rows`).

    `color_map` — цвета дисциплин (если передан, используется как есть;
    недостающие добираются локальной раскладкой). `max_rows` — предел
    строк графика (по умолчанию `GANTT_MAX_ROWS`); лишние комплекты
    отрезаются, а в `fig.layout.meta` пишется:
        total / shown / truncated / height.

    Ничего не рисует и не требует Streamlit — можно проверять без него.
    Пустой срез → пустая фигура (meta: total=0), без исключений.
    """
    rows = gantt_rows(kits, drawings)
    total = len(rows)
    meta = {"total": total, "shown": 0, "truncated": False,
            "height": GANTT_BASE_PX}

    fig = go.Figure()
    if total == 0:
        fig.update_layout(
            height=GANTT_BASE_PX,
            margin=dict(l=10, r=20, t=60, b=40),
            meta=meta,
        )
        return fig

    limit = GANTT_MAX_ROWS if max_rows is None else max(1, int(max_rows))

    # Отбор строк под предел высоты: строки-заголовки зданий тоже считаем.
    row_order: list[str] = []          # подписи по y, сверху вниз
    headers: list[tuple[str, str]] = []  # (подпись строки y, текст здания)
    kept: list[dict] = []
    all_codes = {_cell(c) for c in rows["code"].tolist()}
    for building_label, group_rows in gantt_groups(rows):
        if len(row_order) + 2 > limit:   # нужно место на заголовок и строку
            break
        header_label = BUILDING_HEADER_PREFIX + building_label
        if header_label in all_codes:
            header_label = BUILDING_HEADER_PREFIX + header_label
        row_order.append(header_label)
        headers.append((header_label, building_label))
        for record in group_rows:
            if len(row_order) >= limit:
                break
            row_order.append(record["code"])
            kept.append(record)

    shown = len(kept)
    meta.update({
        "shown": shown,
        "truncated": shown < total,
        "height": min(GANTT_MAX_HEIGHT,
                      GANTT_BASE_PX + GANTT_ROW_PX * len(row_order)),
    })

    lookup = _color_lookup([r["discipline"] for r in kept], color_map)
    disciplines = sorted({r["discipline"] for r in kept},
                         key=lambda d: (d == NO_DISCIPLINE, d))

    for discipline in disciplines:
        subset = [r for r in kept if r["discipline"] == discipline]
        durations = []
        for record in subset:
            days = (record["end"] - record["start"]).days
            # Одна дата (или конец раньше начала) — минимальная полоса 1 день.
            days = max(1, days)
            durations.append(days * MS_PER_DAY)
        fig.add_trace(go.Bar(
            name=_legend_title(discipline),
            orientation="h",
            y=[r["code"] for r in subset],
            x=durations,
            base=[r["start"] for r in subset],
            customdata=[_row_customdata(r) for r in subset],
            hovertemplate=BAR_HOVER_TEMPLATE,
            marker=dict(color=lookup.get(discipline, DISCIPLINE_PALETTE[0]),
                        line=dict(width=0)),
            showlegend=True,
        ))

    # Ромбики «Срок готовности» — отдельный (последний) трейс.
    due_rows = [r for r in kept if r["due"] is not None]
    if due_rows:
        fig.add_trace(go.Scatter(
            name="Срок готовности",
            mode="markers",
            x=[r["due"] for r in due_rows],
            y=[r["code"] for r in due_rows],
            customdata=[
                [_fmt_day(r["due"]), r.get("name") or "—",
                 r.get("building") or NO_BUILDING_HEADER,
                 _plan_dates_text(r), r.get("plan_status") or "—"]
                for r in due_rows
            ],
            hovertemplate=DUE_HOVER_TEMPLATE,
            marker=dict(symbol="diamond", size=11, color=DUE_COLOR,
                        line=dict(color=DUE_LINE_COLOR, width=1)),
            showlegend=True,
        ))

    # Подписи зданий — аннотации у левого края группы.
    for header_label, building_label in headers:
        fig.add_annotation(
            x=0.002, xref="paper",
            y=header_label, yref="y",
            text=f"<b>{building_label}</b>",
            showarrow=False,
            xanchor="left", yanchor="middle",
            align="left",
            font=dict(size=12, color=BUILDING_HEADER_COLOR),
        )

    fig.update_layout(
        height=meta["height"],
        margin=dict(l=10, r=20, t=60, b=40),
        barmode="overlay",
        bargap=0.35,
        plot_bgcolor="#FFFFFF",
        legend=dict(
            orientation="h",
            yanchor="bottom", y=1.0,
            xanchor="left", x=0,
            font=dict(size=11),
            title_text="Дисциплина",
        ),
        xaxis=dict(
            type="date",
            tickformat="%d.%m.%Y",
            title_text="Плановая дата",
            showgrid=True,
            gridcolor="#E8ECF1",
            zeroline=False,
            automargin=True,
        ),
        yaxis=dict(
            categoryorder="array",
            categoryarray=list(reversed(row_order)),
            tickfont=dict(size=11),
            automargin=True,
            title_text="Комплект",
            showgrid=False,
        ),
        hoverlabel=dict(font=dict(size=12)),
        meta=meta,
    )
    return fig


def _render_gantt(kits: pd.DataFrame, filtered: pd.DataFrame,
                  drawings: pd.DataFrame | None) -> None:
    """Отрисовать диаграмму Ганта над таблицей (срез — тот же, что у таблицы).

    Комплекты берутся из отфильтрованного среза `filtered` (таблица вкладки)
    по шифру; цвета дисциплин — по всей ведомости, чтобы не менялись
    при смене фильтров. Нет дат / нет чертежей → сообщение, без падений.
    """
    if drawings is None:
        return
    if kits is None or len(kits) == 0 or "code" not in kits.columns:
        return

    codes = {_cell(c) for c in filtered["Шифр РД"].tolist()} if len(filtered) else set()
    slice_kits = kits[kits["code"].map(_cell).isin(codes)]

    rows = gantt_rows(slice_kits, drawings)
    if len(rows) == 0:
        st.info(NO_DATES_MESSAGE)
        return

    color_map = discipline_colors(
        kits["discipline"].tolist() if "discipline" in kits.columns else [])
    fig = build_gantt(slice_kits, drawings, color_map=color_map)
    meta = fig.layout.meta or {}
    if meta.get("truncated"):
        st.caption(
            f"Показаны первые **{meta.get('shown', 0)}** из "
            f"**{meta.get('total', 0)}** комплектов — сузьте фильтры.")
    st.plotly_chart(fig, width="stretch", key=KEY_GANTT)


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

    try:
        drawings = load_plan_drawings()
    except Exception as exc:  # noqa: BLE001 — вкладка не должна падать
        st.error(f"Не удалось прочитать ведомость чертежей: {exc}")
        drawings = None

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

    # Диаграмма Ганта — над таблицей, по тому же отфильтрованному срезу.
    _render_gantt(kits, filtered, drawings)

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
