# -*- coding: utf-8 -*-
"""Поиск основной таблицы в sheetN.xml (без openpyxl).

Детект шапки — по СОДЕРЖИМОМУ строки: в строке-шапке есть «шифр … РД»
(как в парсере перечня СВОК) и набор заголовков колонок таблицы.
Титульные строки и сводка вверху листа шапкой не считаются: в них нет
шифра РД. Правая граница таблицы считается по СТРОКАМ ДАННЫХ, а не по
максимуму листа — сводка вверху шире таблицы и в границу не входит.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Заголовки, встречающиеся в шапках перечней комплектов РД.
_KNOWN_HEADERS = (
    "номер п/п", "исполнитель", "шифр рд", "шифр", "наименован",
    "раздел", "марка", "этап", "дисциплин", "здание", "этаж",
    "примечани", "статус", "ревизи", "дата выдачи", "процесс",
    "наличие", "срок",
)

# Известные заголовки, которые в одиночку НЕ делают строку шапкой:
# титульные надписи листа («Состав рабочей документации», «Ведомость»).
_TITLE_NOISE = (
    "состав рабочей документации", "ведомость", "титульный",
    "архитектурно-строительные", "монорельсовые",
)

_ROW_RE = re.compile(r'<row\b([^>]*?)(?:/>|>(.*?)</row>)', re.S)
_CELL_RE = re.compile(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', re.S)
_ATTR_R = re.compile(r'\br="([A-Z]+)(\d+)"')
_ROW_NUM = re.compile(r'\br="(\d+)"')
_ATTR_S = re.compile(r'\bs="(\d+)"')


# ---------------------------------------------------------------------------
#  Примитивы XML
# ---------------------------------------------------------------------------
def col_idx(letter: str) -> int:
    """Буква колонки → номер (A=1)."""
    n = 0
    for ch in letter.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def col_letter(idx: int) -> str:
    """Номер колонки → буква (1=A)."""
    s = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        s = chr(65 + rem) + s
    return s


def xml_escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def iter_rows(sheet_xml: str, start_pos: int = 0):
    """Ленивый обход <row>: (номер, атрибуты, тело, start, end).

    Тело — None для пустых строк (<row .../>). Обход останавливается,
    когда вызывающий делает break: до конца 92-мегабайтного листа дело
    не доходит, если таблица кончается в первых сотнях строк.
    """
    for m in _ROW_RE.finditer(sheet_xml, start_pos):
        attrs = m.group(1)
        rm = _ROW_NUM.search(attrs)
        if not rm:
            continue
        yield int(rm.group(1)), attrs, m.group(2), m.start(), m.end()


def iter_cells(row_body: str):
    """Обход <c> в строке: (ref, буква, номер строки, атрибуты, содержимое)."""
    if not row_body:
        return
    for m in _CELL_RE.finditer(row_body):
        attrs = m.group(1)
        rm = _ATTR_R.search(attrs)
        if not rm:
            continue
        yield rm.group(0)[3:-1], rm.group(1), int(rm.group(2)), attrs, m.group(2) or ""


def cell_text(attrs: str, inner: str, shared: list[str]) -> str:
    """Текст ячейки: inlineStr/str/число/shared string."""
    m = re.search(r"<t[^>]*>(.*?)</t>", inner, re.S)
    if m:
        return m.group(1).strip()
    m = re.search(r"<v>(.*?)</v>", inner, re.S)
    if not m:
        return ""
    raw = m.group(1).strip()
    if 't="s"' in attrs:
        try:
            return shared[int(raw)].strip()
        except (ValueError, IndexError):
            return ""
    return raw


def cell_style(attrs: str) -> str | None:
    m = _ATTR_S.search(attrs)
    return m.group(1) if m else None


def norm_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("\xa0", " ")
                  .strip().lower())


# ---------------------------------------------------------------------------
#  Детект таблицы
# ---------------------------------------------------------------------------
@dataclass
class TableInfo:
    header_row: int          # строка шапки
    insert_at_col: int       # первая свободная колонка справа от таблицы
    last_data_row: int       # последняя строка с шифром РД
    first_data_row: int      # первая строка данных (для отчёта)
    cipher_col: int          # колонка с шифрами РД
    max_data_col: int        # правая граница таблицы по строкам данных
    header_style: str | None  # стиль ячейки шапки (образец)
    header_texts: dict       # {номер колонки: текст} шапки


def _row_cells(row_body: str, shared: list[str]) -> tuple[dict[int, str], dict[int, str]]:
    """{номер колонки: текст} и {номер колонки: стиль}."""
    texts: dict[int, str] = {}
    styles: dict[int, str] = {}
    for _ref, letter, _rid, attrs, inner in iter_cells(row_body):
        col = col_idx(letter)
        text = cell_text(attrs, inner, shared)
        if text:
            texts[col] = text
        style = cell_style(attrs)
        if style:
            styles[col] = style
    return texts, styles


def detect_table(sheet_xml: str, shared_strings: list[str] | None = None,
                 scan_limit_row: int = 800,
                 empty_streak_limit: int = 80) -> TableInfo:
    """Найти шапку и границы основной таблицы.

    Шапка — строка, где есть «шифр РД» и не меньше трёх известных
    заголовков. Сводка/титул (без шифра) шапкой не считаются. Если такой
    строки нет — RuntimeError «основная таблица не обнаружена».
    """
    shared = shared_strings or []

    header_row = None
    header_score = 0
    header_cells: dict[int, str] = {}
    header_styles: dict[int, str] = {}

    for rid, _attrs, body, _s, _e in iter_rows(sheet_xml):
        if rid > scan_limit_row:
            break
        if not body:
            continue
        texts, styles = _row_cells(body, shared)
        if len(texts) < 4:
            continue
        joined = norm_text(" ".join(texts.values()))
        if any(noise in joined for noise in _TITLE_NOISE):
            continue
        has_cipher = any("шифр" in norm_text(t) for t in texts.values())
        if not has_cipher:
            continue
        score = sum(1 for t in texts.values()
                    if any(k in norm_text(t) for k in _KNOWN_HEADERS))
        if score < 3:
            continue
        # Приоритет — строке с «шифр рд», затем — с большим числом заголовков.
        strong = any("шифр" in norm_text(t) and "рд" in norm_text(t)
                     for t in texts.values())
        weighted = score + (10 if strong else 0)
        if weighted > header_score:
            header_row, header_score = rid, weighted
            header_cells, header_styles = texts, styles

    if header_row is None:
        raise RuntimeError("основная таблица не обнаружена")

    # Колонка с шифрами РД — ячейка шапки, где «шифр» (приоритет «рд»).
    cipher_col = None
    for col, text in sorted(header_cells.items()):
        nt = norm_text(text)
        if "шифр" in nt:
            cipher_col = col
            if "рд" in nt:
                break
    if cipher_col is None:
        raise RuntimeError("основная таблица не обнаружена: нет колонки шифров РД")

    header_style = header_styles.get(cipher_col)
    if header_style is None and header_styles:
        header_style = header_styles[max(header_styles)]

    # Границы по строкам данных: сканируем вперёд до длинного ряда пустых
    # строк (хвост листа — форматированные пустые строки на миллион).
    max_data_col = 0
    last_data_row = header_row
    first_data_row = None
    empty_streak = 0
    for rid, _attrs, body, _s, _e in iter_rows(sheet_xml):
        if rid <= header_row:
            continue
        texts, _styles = _row_cells(body or "", shared) if body else ({}, {})
        if not texts:
            empty_streak += 1
            if empty_streak >= empty_streak_limit and last_data_row > header_row:
                break
            continue
        empty_streak = 0
        max_data_col = max(max_data_col, max(texts))
        if texts.get(cipher_col):
            if first_data_row is None:
                first_data_row = rid
            last_data_row = rid

    if last_data_row <= header_row or max_data_col == 0:
        raise RuntimeError(
            "основная таблица не обнаружена: ниже шапки нет строк с шифрами РД")

    return TableInfo(
        header_row=header_row,
        insert_at_col=max_data_col + 1,
        last_data_row=last_data_row,
        first_data_row=first_data_row or (header_row + 1),
        cipher_col=cipher_col,
        max_data_col=max_data_col,
        header_style=header_style,
        header_texts=header_cells,
    )


def find_insert_point(sheet_xml: str, shared_strings: list[str] | None = None
                      ) -> tuple[int, int]:
    """Совместимость: (header_row, insert_at_col)."""
    info = detect_table(sheet_xml, shared_strings)
    return info.header_row, info.insert_at_col


def detect_header_row(sheet_xml: str, shared_strings: list[str] | None = None
                      ) -> int | None:
    """Совместимость: только строка шапки (None, если таблицы нет)."""
    try:
        return detect_table(sheet_xml, shared_strings).header_row
    except RuntimeError:
        return None
