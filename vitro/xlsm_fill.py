# -*- coding: utf-8 -*-
"""Значения колонок статусов СО/ВОР из витрины documents_sovr.

Два блока по 5 колонок (как в самой функции «Добавить статусы СО и ВОР»):
«СО» и «ВОР» — ревизия, статус, дата выдачи, дата получения статуса,
номер процесса. Значения берутся из sovr_data (DataFrame витрины),
ключ — шифр комплекта + вид листа. Шифры сопоставляются через
normalize_kit_code (как в парсере перечня СВОК).
"""
from __future__ import annotations

from datetime import date, datetime

from vitro.xlsm_detect import cell_text, iter_cells, norm_text

# (подпись в шапке, значение sheet_number в БД)
BLOCKS = (("СО", "СО"), ("ВОР", "ВР"))

FIELD_TITLES = (
    "Ревизия", "Статус", "Дата выдачи",
    "Дата получения статуса", "№ процесса",
)


def header_titles() -> list[str]:
    """10 заголовков: «Ревизия СО» … «№ процесса ВОР»."""
    return [f"{title} {label}" for label, _kind in BLOCKS for title in FIELD_TITLES]


def _fmt_date_ru(value) -> str:
    """Дата → ДД.ММ.ГГГГ; пусто/непарсируемое → пустая строка."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    text = str(value).strip()
    if not text or text.lower() in ("none", "nan", "nat", "<na>"):
        return ""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        pass
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        return ""


def _fmt_text(value) -> str:
    """Текст значения; null/NaN/«None» → пустая строка."""
    if value is None:
        return ""
    text = str(value).strip()
    if not text or text.lower() in ("none", "nan", "nat", "<na>"):
        return ""
    if text.endswith(".0"):
        head = text[:-2]
        if head.isdigit():
            return head
    return text


def _fmt_workflow(value) -> str:
    """№ процесса: 23412.0 → «23412»; пусто → пустая строка."""
    text = _fmt_text(value)
    if not text:
        return ""
    try:
        number = float(text)
    except (TypeError, ValueError):
        return text
    return str(int(number)) if number.is_integer() else text


def build_status_index(sovr_data) -> dict[tuple[str, str], tuple[str, ...]]:
    """{(нормализованный шифр, «СО»/«ВР»): 5 значений для колонок}."""
    if sovr_data is None:
        return {}
    try:
        empty = sovr_data.empty
    except AttributeError:
        return {}
    if empty:
        return {}

    from vitro.sheets import normalize_kit_code

    index: dict[tuple[str, str], tuple[str, ...]] = {}
    for _pos, row in sovr_data.iterrows():
        code = normalize_kit_code(row.get("complex"))
        kind = _fmt_text(row.get("sheet_number")).upper()
        if not code or kind not in ("СО", "ВР"):
            continue
        index[(code, kind)] = (
            _fmt_text(row.get("revision")),
            _fmt_text(row.get("status")),
            _fmt_date_ru(row.get("send_date")),
            _fmt_date_ru(row.get("status_date")),
            _fmt_workflow(row.get("workflow_id")),
        )
    return index


def is_not_issued(text: str) -> bool:
    """«Не выдается» в колонке текущего статуса ВОР (trim, ё, регистр)."""
    normalized = norm_text(text).replace("ё", "е")
    return "не выд" in normalized


# ---------------------------------------------------------------------------
#  Рамки: переиспользуем существующие стили книги (styles.xml не меняем)
# ---------------------------------------------------------------------------
_BUILTIN_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def build_style_info(styles_xml: str) -> dict[str, dict]:
    """{индекс стиля cellXfs (s): {edges, h, v, fill}}.

    edges — стороны рамки с видимой линией ("lrtb" и т.п.);
    h/v — horizontal/vertical выравнивание (None, если не задано);
    fill — fillId (0 = без заливки).
    """
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(styles_xml)
    except ET.ParseError:
        return {}

    borders_node = root.find(f"{_BUILTIN_NS}borders")
    borders = list(borders_node.findall(f"{_BUILTIN_NS}border")) \
        if borders_node is not None else []

    def _edges(border_id: int) -> str:
        if not (0 <= border_id < len(borders)):
            return ""
        out = []
        for edge in ("left", "right", "top", "bottom"):
            node = borders[border_id].find(f"{_BUILTIN_NS}{edge}")
            style = node.get("style") if node is not None else None
            if style and style != "none":
                out.append(edge[0])
        return "".join(out)

    cell_xfs = root.find(f"{_BUILTIN_NS}cellXfs")
    if cell_xfs is None:
        return {}
    result: dict[str, dict] = {}
    for index, xf in enumerate(cell_xfs.findall(f"{_BUILTIN_NS}xf")):
        try:
            border_id = int(xf.get("borderId") or 0)
        except ValueError:
            border_id = 0
        alignment = xf.find(f"{_BUILTIN_NS}alignment")
        result[str(index)] = {
            "edges": _edges(border_id),
            "h": alignment.get("horizontal") if alignment is not None else None,
            "v": alignment.get("vertical") if alignment is not None else None,
            "fill": int(xf.get("fillId") or 0),
        }
    return result


def build_border_style_map(styles_xml: str) -> dict[str, bool]:
    """{индекс стиля cellXfs (s): есть ли видимая рамка хотя бы с одной стороны}."""
    return {s: bool(info["edges"])
            for s, info in build_style_info(styles_xml).items()}


def row_border_style(cells: dict[int, str | None], border_map: dict[str, bool],
                     prefer_col: int) -> str | None:
    """Стиль с рамкой для новой ячейки строки.

    Приоритет: ячейка правой границы таблицы (W) той же строки, затем —
    самая правая ячейка строки с рамкой (типовой стиль данных таблицы).
    Пустая строка без стилей → None (вызывающий берёт типовой стиль).
    """
    preferred = cells.get(prefer_col)
    if preferred and border_map.get(preferred):
        return preferred
    for col in sorted(cells, reverse=True):
        style = cells[col]
        if style and border_map.get(style):
            return style
    return None


def row_texts(row_body: str, shared: list[str]) -> dict[int, str]:
    """{номер колонки: текст} для строки."""
    from vitro.xlsm_detect import col_idx

    texts: dict[int, str] = {}
    for _ref, letter, _rid, attrs, inner in iter_cells(row_body or ""):
        value = cell_text(attrs, inner, shared)
        if value:
            texts[col_idx(letter)] = value
    return texts


def values_for_row(row_body: str, shared: list[str],
                   index: dict[tuple[str, str], tuple[str, ...]],
                   cipher_col: int, vor_status_col: int) -> list[str]:
    """10 значений (СО×5, ВОР×5) для строки данных; пустая строка = пропуск."""
    from vitro.sheets import normalize_kit_code

    texts = row_texts(row_body, shared)
    code = normalize_kit_code(texts.get(cipher_col, ""))
    if not code:
        return []
    vor_suppressed = is_not_issued(texts.get(vor_status_col, ""))

    values: list[str] = []
    for _label, kind in BLOCKS:
        if kind == "ВР" and vor_suppressed:
            values.extend(("", "", "", "", ""))
            continue
        values.extend(index.get((code, kind), ("", "", "", "", "")))
    return values
