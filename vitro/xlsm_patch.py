# -*- coding: utf-8 -*-
"""Точечная правка .xlsm: меняется ТОЛЬКО sheetN.xml листа с таблицей.

Ни openpyxl, ни пересборка книги: архив копируется часть-в-часть с
исходным compress_type, подменяется один sheetN.xml. Drawings, tables,
vbaProject.bin, styles.xml, sharedStrings.xml и все rels остаются
байт-в-байт.

Колонки статусов СО/ВОР (два блока по 5) добавляются ВПЛОТНУЮ к правой
границе основной таблицы. Граница считается по строкам данных: сводка
вверху листа шире таблицы и в границу не входит, поэтому её ячейки не
сдвигаются и не затрагиваются.

Рамки: всем новым ячейкам (включая пустые) присваивается индекс стиля
s= существующей ячейки таблицы с границами — правого края (W) той же
строки, иначе самой правой рамочной ячейки строки, иначе типового стиля
данных. styles.xml не меняется (новых стилей не создаём).
"""
from __future__ import annotations

import io
import re
import time
import zipfile
from collections import Counter

from vitro.xlsm_detect import (
    TableInfo, cell_style, cell_text, col_idx, col_letter, detect_table,
    iter_cells, iter_rows, norm_text, xml_escape,
)
from vitro.xlsm_fill import (
    BLOCKS, FIELD_TITLES, build_border_style_map, build_status_index,
    build_style_info, header_titles, row_border_style, values_for_row,
)


def _status_count() -> int:
    return len(BLOCKS) * len(FIELD_TITLES)


# ---------------------------------------------------------------------------
#  Сдвиг (общий случай: справа от точки вставки в строках данных есть ячейки)
# ---------------------------------------------------------------------------
def _shift_ref(ref: str, insert_at: int, count: int) -> str:
    m = re.match(r"([A-Z]+)(\d+)$", ref)
    if not m:
        return ref
    letter, row = m.group(1), m.group(2)
    idx = col_idx(letter)
    if idx >= insert_at:
        idx += count
    return f"{col_letter(idx)}{row}"


def _shift_formula(formula: str, insert_at: int, count: int) -> str:
    """Сдвиг ссылок A1 внутри формулы (без имён и строк в кавычках)."""
    def _repl(m):
        prefix = m.group(1)
        return prefix + _shift_ref(m.group(2), insert_at, count)
    return re.sub(r'(\$?[A-Z]{1,3}\$?)(\d{1,7})(?![\d(])', _repl, formula)


def _shift_row_cells(cells: list[tuple[int, str]], insert_at: int,
                     count: int) -> list[tuple[int, str]]:
    shifted: list[tuple[int, str]] = []
    for col, cell_xml in cells:
        if col < insert_at:
            shifted.append((col, cell_xml))
            continue

        def _attrs_repl(m):
            attrs = m.group(0)
            attrs = re.sub(r'(r=")([A-Z]+\d+)(")',
                           lambda mm: f'{mm.group(1)}{_shift_ref(mm.group(2), insert_at, count)}{mm.group(3)}',
                           attrs, count=1)
            return attrs

        cell_xml = re.sub(r"<c\b[^>]*?/?>", _attrs_repl, cell_xml, count=1)
        cell_xml = re.sub(
            r"<f[^>]*>(.*?)</f>",
            lambda m: m.group(0).replace(m.group(1), _shift_formula(m.group(1), insert_at, count)),
            cell_xml, flags=re.S)
        shifted.append((col + count, cell_xml))
    return shifted


# ---------------------------------------------------------------------------
#  Строки
# ---------------------------------------------------------------------------
def _split_row(row_xml: str) -> tuple[str, str, list[tuple[int, str]]]:
    """(открывающий тег, закрывающий тег, [(колонка, xml ячейки)])."""
    m = re.match(r"(<row\b[^>]*?)(/>|>)", row_xml, re.S)
    if not m:
        return row_xml, "", []
    open_tag = m.group(1) + ">"
    cells: list[tuple[int, str]] = []
    for cm in re.finditer(r"<c\b[^>]*?(?:/>|>.*?</c>)", row_xml, re.S):
        cell_xml = cm.group(0)
        rm = re.search(r'\br="([A-Z]+)\d+"', cell_xml)
        if not rm:
            continue
        cells.append((col_idx(rm.group(1)), cell_xml))
    return open_tag, "</row>", cells


def _make_cell(col: int, row: int, text: str, style: str | None) -> str:
    """Ячейка с текстом или пустая — со стилем (рамки) в обоих случаях."""
    style_attr = f' s="{style}"' if style else ""
    ref = f"{col_letter(col)}{row}"
    if not text:
        return f'<c r="{ref}"{style_attr}/>'
    return (f'<c r="{ref}"{style_attr} t="inlineStr">'
            f'<is><t xml:space="preserve">{xml_escape(text)}</t></is></c>')


def _rebuild_row(row_xml: str, insert_at: int, count: int,
                 new_cells: list[tuple[int, str]]) -> str:
    open_tag, close_tag, cells = _split_row(row_xml)
    cells = _shift_row_cells(cells, insert_at, count)
    cells.extend(new_cells)
    cells.sort(key=lambda item: item[0])
    if not close_tag:
        close_tag = "</row>"
    # spans — подсказка Excel о диапазоне колонок строки; держим её верной.
    if cells:
        last_col = cells[-1][0]
        open_tag = re.sub(r'spans="\d+:\d+"', f'spans="1:{last_col}"', open_tag)
    return open_tag + "".join(xml for _col, xml in cells) + close_tag


# ---------------------------------------------------------------------------
#  Основной проход
# ---------------------------------------------------------------------------
def _sheet_xml_and_shared(src: zipfile.ZipFile, part: str,
                          cached_xml: str | None = None
                          ) -> tuple[str, list[str], dict[str, dict]]:
    sheet_xml = cached_xml
    if sheet_xml is None:
        sheet_xml = src.read(part).decode("utf-8")
    shared: list[str] = []
    if "xl/sharedStrings.xml" in src.namelist():
        shared_xml = src.read("xl/sharedStrings.xml").decode("utf-8", "replace")
        shared = [re.sub(r"<[^>]+>", "", item) for item in
                  re.findall(r"<si>(.*?)</si>", shared_xml, re.S)]
    style_info: dict[str, dict] = {}
    if "xl/styles.xml" in src.namelist():
        styles_xml = src.read("xl/styles.xml").decode("utf-8", "replace")
        style_info = build_style_info(styles_xml)
    return sheet_xml, shared, style_info


def _row_border_styles(head: str, info: TableInfo,
                       border_map: dict[str, bool]
                       ) -> tuple[dict[int, str | None], str | None]:
    """Стиль с рамками для каждой строки данных + типовой запасной стиль.

    Берём индекс s= уже существующей ячейки таблицы: правый край (W) той же
    строки, иначе — самая правая ячейка строки с рамкой. Новые стили не
    создаются, styles.xml не меняется.
    """
    styles: dict[int, str | None] = {}
    counts: Counter[str] = Counter()
    for rid, _attrs, body, _s, _e in iter_rows(head, 0):
        if rid < info.first_data_row:
            continue
        if rid > info.last_data_row:
            break
        cells = {}
        for _ref, letter, _r, attrs, _inner in iter_cells(body or ""):
            cells[col_idx(letter)] = cell_style(attrs)
        style = row_border_style(cells, border_map, info.max_data_col)
        styles[rid] = style
        if style:
            counts[style] += 1
    fallback = counts.most_common(1)[0][0] if counts else None
    return styles, fallback


def _style_usage(head: str) -> Counter[str]:
    """Сколько раз каждый стиль s= встречается на листе (для выбора типового)."""
    usage: Counter[str] = Counter()
    for _rid, _attrs, body, _s, _e in iter_rows(head, 0):
        for _ref, _letter, _r, attrs, _inner in iter_cells(body or ""):
            style = cell_style(attrs)
            if style:
                usage[style] += 1
    return usage


def _pick_header_style(head: str, info: TableInfo,
                       style_info: dict[str, dict],
                       fallback: str | None) -> str | None:
    """Стиль шапки таблицы с ГОРИЗОНТАЛЬНОЙ нижней границей.

    Среди ячеек строки шапки ищется самый частый стиль, у которого есть
    нижняя граница (в этом файле — s=381 у M..V). Верхняя линия шапки
    получается от нижней границы полосы даты (merge X12:AG12).
    """
    styles: list[str] = []
    for rid, _attrs, body, _s, _e in iter_rows(head, 0):
        if rid != info.header_row:
            continue
        for _ref, _letter, _r, attrs, _inner in iter_cells(body or ""):
            style = cell_style(attrs)
            if style:
                styles.append(style)
    candidates = [s for s in styles
                  if "b" in style_info.get(s, {}).get("edges", "")]
    if not candidates:
        return fallback
    return Counter(candidates).most_common(1)[0][0]


def _pick_band_style(style_info: dict[str, dict], usage: Counter[str],
                     fallback: str | None) -> str | None:
    """Существующий стиль для полосы даты: центр/центр + рамка-коробка."""
    candidates = [s for s, info in style_info.items()
                  if info.get("h") == "center" and info.get("v") == "center"
                  and set("lrtb") <= set(info.get("edges", ""))]
    no_fill = [s for s in candidates if style_info[s].get("fill", 0) == 0]
    pool = no_fill or candidates
    if not pool:
        return fallback
    return max(pool, key=lambda s: usage.get(s, 0))


def _add_merge_cell(sheet_xml: str, ref: str) -> str:
    """Добавить <mergeCell ref="..."/> в корректное место листа."""
    if "<mergeCells" in sheet_xml:
        count_m = re.search(r'<mergeCells([^>]*)count="(\d+)"', sheet_xml)
        if count_m:
            total = int(count_m.group(2)) + 1
            sheet_xml = (sheet_xml[:count_m.start()]
                         + f'<mergeCells{count_m.group(1)}count="{total}"'
                         + sheet_xml[count_m.end():])
        return re.sub(r"</mergeCells>", f'<mergeCell ref="{ref}"/></mergeCells>',
                      sheet_xml, count=1)

    merge_xml = f'<mergeCells count="1"><mergeCell ref="{ref}"/></mergeCells>'
    after = sheet_xml.find("</sheetData>")
    if after < 0:
        raise RuntimeError("лист без sheetData: merge не вставить")
    anchors = ("<phoneticPr", "<conditionalFormatting", "<dataValidations",
               "<hyperlinks", "<printOptions", "<pageMargins", "<pageSetup",
               "<headerFooter", "<drawing", "<legacyDrawing", "<tableParts",
               "<extLst")
    pos = len(sheet_xml)
    for anchor in anchors:
        found = sheet_xml.find(anchor, after)
        if found >= 0:
            pos = min(pos, found)
    return sheet_xml[:pos] + merge_xml + sheet_xml[pos:]


def _ensure_row_visible(sheet_xml: str, row_num: int) -> tuple[str, bool]:
    """Снять hidden со строки, если она скрыта.

    В контрольном файле строка 12 (сразу над шапкой) скрыта вместе с 9–11.
    Дата в скрытой строке была бы не видна, поэтому именно эта строка
    делается видимой — без сдвигов, меняется только атрибут hidden.
    """
    m = re.search(r'<row r="%d"([^>]*?)(/>|>)' % row_num, sheet_xml)
    if not m:
        return sheet_xml, False
    attrs = m.group(1)
    if 'hidden="1"' not in attrs:
        return sheet_xml, False
    new_attrs = re.sub(r'\s+hidden="1"', "", attrs)
    new_row = f'<row r="{row_num}"{new_attrs}{m.group(2)}'
    return sheet_xml[:m.start()] + new_row + sheet_xml[m.end():], True


def enrich_xlsm_in_place(source_bytes: bytes, sheet_name: str | None,
                         sovr_data, is_xlsm: bool,
                         sheet_part: str | None = None) -> bytes:
    """Точечно вставить статусы СО/ВОР в лист с основной таблицей."""
    t_all = time.perf_counter()

    with zipfile.ZipFile(io.BytesIO(source_bytes)) as src:
        if sheet_part:
            part, cached_xml = sheet_part, None
        else:
            from vitro.xlsm_sheet_pick import find_table_sheet
            part, cached_xml = find_table_sheet(source_bytes, sheet_name)
        if part is None:
            raise RuntimeError("основная таблица не обнаружена: в архиве нет листов")
        sheet_xml, shared, style_info = _sheet_xml_and_shared(src, part, cached_xml)
    print(f"[enrich] лист с таблицей: {part}", flush=True)
    border_map = {s: bool(info.get("edges"))
                  for s, info in style_info.items()}

    t0 = time.perf_counter()
    info: TableInfo = detect_table(sheet_xml, shared)
    print(f"[enrich] детект таблицы: шапка row={info.header_row}, "
          f"данные {info.first_data_row}..{info.last_data_row}, "
          f"правый край {col_letter(info.max_data_col)}({info.max_data_col}) "
          f"-> вставка {col_letter(info.insert_at_col)}({info.insert_at_col}), "
          f"шифр в {col_letter(info.cipher_col)}({info.cipher_col}), "
          f"за {time.perf_counter() - t0:.2f} с", flush=True)

    # Повторный прогон по уже обогащённому файлу не должен добавлять второй
    # блок: иначе справа появились бы дубли колонок.
    existing = {norm_text(text) for text in info.header_texts.values()}
    duplicates = [title for title in header_titles()
                  if norm_text(title) in existing]
    if duplicates:
        raise RuntimeError(
            f"в файле уже есть колонки статусов СО/ВОР (шапка «{duplicates[0]}» "
            f"в строке {info.header_row}) — повторное добавление не требуется")


    count = _status_count()
    insert_at = info.insert_at_col

    # Хвост листа (миллион пустых форматированных строк) не разбираем:
    # ограничиваем правку областью таблицы.
    next_row_marker = f'<row r="{info.last_data_row + 1}"'
    split_pos = sheet_xml.find(next_row_marker)
    if split_pos < 0:
        split_pos = len(sheet_xml)
    head, tail = sheet_xml[:split_pos], sheet_xml[split_pos:]

    index = build_status_index(sovr_data)
    print(f"[enrich] витрина: {len(index)} записей (шифр+вид)", flush=True)

    t0 = time.perf_counter()
    row_styles, fallback_style = _row_border_styles(head, info, border_map)
    style_usage = _style_usage(head)
    header_style = _pick_header_style(head, info, style_info, info.header_style)
    band_style = _pick_band_style(style_info, style_usage, header_style)
    print(f"[enrich] стили рамок: строк {len(row_styles)}, типовой стиль s={fallback_style}; "
          f"шапка X..AG: s={header_style} "
          f"(рамки {style_info.get(header_style, {}).get('edges')!r}); "
          f"полоса даты: s={band_style} "
          f"(h={style_info.get(band_style, {}).get('h')}, "
          f"v={style_info.get(band_style, {}).get('v')}, "
          f"рамки {style_info.get(band_style, {}).get('edges')!r}); "
          f"за {time.perf_counter() - t0:.2f} с", flush=True)

    date_row = info.header_row - 1
    date_ref = f"{col_letter(insert_at)}{date_row}"
    merge_ref = (f"{col_letter(insert_at)}{date_row}:"
                 f"{col_letter(insert_at + count - 1)}{date_row}")

    # Заголовки шапки — по образцу реальной шапки таблицы (с нижней границей).
    header_cells = [
        (insert_at + i, _make_cell(insert_at + i, info.header_row, title,
                                   header_style))
        for i, title in enumerate(header_titles())
    ]

    # Полоса даты над шапкой: весь диапазон X..AG со стилем, текст — в X.
    band_cells = [
        (insert_at + i, _make_cell(insert_at + i, date_row, "", band_style))
        for i in range(count)
    ]

    replacements: dict[int, str] = {}
    styled_rows = 0
    filled_rows = 0
    filled_cells = 0
    for rid, _attrs, body, start, end in iter_rows(head, 0):
        if rid > info.last_data_row and rid != date_row:
            break
        row_xml = head[start:end]
        new_cells: list[tuple[int, str]] = []
        if rid == info.header_row:
            new_cells = header_cells
        elif rid == date_row:
            new_cells = band_cells
        elif info.first_data_row <= rid <= info.last_data_row:
            values = values_for_row(body or "", shared, index,
                                    info.cipher_col, col_idx("T"))
            style = row_styles.get(rid) or fallback_style
            for i in range(count):
                value = values[i] if i < len(values) else ""
                new_cells.append((insert_at + i,
                                  _make_cell(insert_at + i, rid, value, style)))
            styled_rows += 1
            if any(values):
                filled_rows += 1
                filled_cells += sum(1 for v in values if v)
        if not new_cells:
            continue
        replacements[rid] = _rebuild_row(row_xml, insert_at, count, new_cells)

    if not replacements:
        raise RuntimeError("колонки статусов не вставлены: строки таблицы не найдены")

    # Сборка head с заменами (без повторных проходов по 92 МБ).
    parts: list[str] = []
    prev = 0
    for rid, _attrs, _body, start, end in iter_rows(head, 0):
        if rid not in replacements:
            continue
        parts.append(head[prev:start])
        parts.append(replacements[rid])
        prev = end
    parts.append(head[prev:])
    new_sheet_xml = "".join(parts) + tail
    print(f"[enrich] правка XML: заголовков {len(header_cells)}, "
          f"строк с рамками {styled_rows}, из них со значениями {filled_rows} "
          f"({filled_cells} ячеек), всего новых ячеек "
          f"{styled_rows * count + len(header_cells) + len(band_cells)}, "
          f"за {time.perf_counter() - t0:.2f} с", flush=True)

    # Дата актуализации — в строке СРАЗУ НАД шапкой, на объединённой полосе
    # X12:AG12. В этом файле такая строка скрыта; иначе дату не увидеть.
    new_sheet_xml, unhidden = _ensure_row_visible(new_sheet_xml, date_row)
    if unhidden:
        print(f"[enrich] строка {date_row} была скрыта — сделана видимой "
              f"(иначе дата в {date_ref} не видна)", flush=True)

    new_sheet_xml = _add_merge_cell(new_sheet_xml, merge_ref)
    print(f"[enrich] объединение полосы даты: {merge_ref} "
          f"(стиль X12..AG12 s={band_style})", flush=True)

    # Дата актуализации из БД + ЕДИНАЯ финальная сборка архива.
    from vitro.xlsm_date import substitute_summary_date_in_archive
    out_bytes = substitute_summary_date_in_archive(
        source_bytes, part, new_sheet_xml,
        date_ref=date_ref, date_style=band_style)
    print(f"[enrich] [TIMING] XML-правка всего: "
          f"{time.perf_counter() - t_all:.2f} с", flush=True)
    return out_bytes
