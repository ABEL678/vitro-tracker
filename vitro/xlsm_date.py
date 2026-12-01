# -*- coding: utf-8 -*-
"""Дата актуализации базы в сводке листа + ЕДИНАЯ финальная сборка .xlsm.

Архив собирается без пересжатия: все части, кроме листа с таблицей,
переносятся БАЙТ-В-БАЙТ (исходные локальные заголовки и сжатые данные,
включая compress_type), центральный каталог копируется с исправленными
смещениями. Пересжимается только изменённый sheetN.xml.

openpyxl не используется: drawings, tables, vbaProject.bin, styles.xml
и прочие части книги остаются ровно такими, какими были.
"""
from __future__ import annotations

import struct
import time
import zlib

_SUMMARY_LABEL = "База актуальна на"
_DATE_SEARCH_LIMIT = 400_000  # сводка живёт в первых строках листа

_LOCAL_SIG = 0x04034B50
_CENTRAL_SIG = 0x02014B50
_EOCD_SIG = 0x06054B50


# ---------------------------------------------------------------------------
#  Дата
# ---------------------------------------------------------------------------
def _summary_date_text() -> str:
    """«База актуальна на ДД.ММ.ГГГГ, ЧЧ:ММ (МСК)» — тот же источник, что в шапке."""
    from vitro.time_utils import fmt_msk
    from vitro.ui.deadlines import _load_last_sync_date

    try:
        stamp = _load_last_sync_date()
    except Exception:  # noqa: BLE001
        stamp = None
    if not stamp:
        return f"{_SUMMARY_LABEL} —"
    return f"{_SUMMARY_LABEL} {fmt_msk(stamp, with_msk_label=True)}"


def _date_cell_xml(ref: str, text: str, style: str | None = None) -> str:
    from vitro.xlsm_detect import xml_escape

    style_attr = f' s="{style}"' if style else ""
    return (f'<c r="{ref}"{style_attr} t="inlineStr">'
            f'<is><t xml:space="preserve">{xml_escape(text)}</t></is></c>')


def _strip_date_cells(sheet_xml: str) -> tuple[str, list[str]]:
    """Убрать прежние ячейки с подписью даты (например, B1 из старых версий).

    B1 больше не используется: дата живёт над шапкой таблицы. Если в
    исходнике B1 пуст (в контрольном файле это так), удалять нечего.
    """
    import re

    removed: list[str] = []
    for _ in range(8):
        head_limit = min(len(sheet_xml), _DATE_SEARCH_LIMIT)
        pos = sheet_xml[:head_limit].lower().find(_SUMMARY_LABEL.lower())
        if pos < 0:
            break
        cell_start = sheet_xml.rfind("<c ", 0, pos)
        cell_end = sheet_xml.find("</c>", pos)
        if cell_start < 0 or cell_end < 0:
            break
        ref_m = re.search(r'r="([A-Z]+\d+)"', sheet_xml[cell_start:cell_start + 200])
        removed.append(ref_m.group(1) if ref_m else "?")
        sheet_xml = sheet_xml[:cell_start] + sheet_xml[cell_end + 4:]
    return sheet_xml, removed


def _put_cell(sheet_xml: str, ref: str, cell_xml: str) -> str:
    """Вставить/заменить ячейку ref в её строке, сохранив порядок колонок."""
    import re

    m_ref = re.match(r"([A-Z]+)(\d+)$", ref)
    if not m_ref:
        raise RuntimeError(f"некорректная ссылка для даты: {ref!r}")
    col = _col_index(m_ref.group(1))
    row_num = int(m_ref.group(2))

    row_pat = re.compile(r'<row r="%d"([^>]*?)(/>|>(.*?)</row>)' % row_num, re.S)
    m = row_pat.search(sheet_xml)
    if not m:
        raise RuntimeError(f"строка {row_num} для даты не найдена")
    attrs, body = m.group(1), (m.group(3) or "")

    # убрать прежнюю ячейку с этой ссылкой (если была)
    body = re.sub(r'<c r="%s"[^>]*?(?:/>|>.*?</c>)' % re.escape(ref), "",
                  body, count=1, flags=re.S)

    cells: list[tuple[int, str]] = []
    for cm in re.finditer(r"<c\b[^>]*?(?:/>|>.*?</c>)", body, re.S):
        xml = cm.group(0)
        rm = re.search(r'\br="([A-Z]+)\d+"', xml)
        if rm:
            cells.append((_col_index(rm.group(1)), xml))
    cells.append((col, cell_xml))
    cells.sort(key=lambda item: item[0])
    body = "".join(xml for _c, xml in cells)

    # spans — подсказка диапазона; растянуть, если вставили правее
    span_m = re.search(r'spans="(\d+):(\d+)"', attrs)
    if span_m:
        last = max(int(span_m.group(2)), cells[-1][0])
        attrs = attrs[:span_m.start()] + f'spans="{span_m.group(1)}:{last}"' + attrs[span_m.end():]

    new_row = f'<row r="{row_num}"{attrs}>{body}</row>'
    return sheet_xml[:m.start()] + new_row + sheet_xml[m.end():]


def _col_index(letter: str) -> int:
    n = 0
    for ch in letter.upper():
        n = n * 26 + (ord(ch) - 64)
    return n



# ---------------------------------------------------------------------------
#  Сборка zip: неизменные части — байт-в-байт
# ---------------------------------------------------------------------------
def _find_eocd(buf: bytes) -> int:
    pos = buf.rfind(struct.pack("<I", _EOCD_SIG))
    if pos < 0:
        raise RuntimeError("файл не является zip-архивом: нет EOCD")
    return pos


def _parse_central(buf: bytes) -> tuple[list[dict], bytes]:
    """Записи центрального каталога + комментарий EOCD."""
    eocd = _find_eocd(buf)
    (_sig, _disk, _cd_disk, _n_disk, n_total,
     cd_size, cd_offset, comment_len) = struct.unpack("<IHHHHIIH", buf[eocd:eocd + 22])
    if n_total == 0xFFFF or cd_offset == 0xFFFFFFFF:
        raise RuntimeError("zip64 не поддерживается")
    entries: list[dict] = []
    pos = cd_offset
    for _ in range(n_total):
        if struct.unpack("<I", buf[pos:pos + 4])[0] != _CENTRAL_SIG:
            raise RuntimeError("повреждён центральный каталог zip")
        (name_len, extra_len, comment_len_i) = struct.unpack("<HHH", buf[pos + 28:pos + 34])
        rec_len = 46 + name_len + extra_len + comment_len_i
        record = bytearray(buf[pos:pos + rec_len])
        name = bytes(record[46:46 + name_len]).decode("utf-8", "replace")
        header_offset = struct.unpack("<I", record[42:46])[0]
        entries.append({
            "name": name,
            "record": record,
            "header_offset": header_offset,
        })
        pos += rec_len
    if pos - cd_offset != cd_size:
        raise RuntimeError("повреждён центральный каталог zip: неполный")
    comment = buf[eocd + 22:eocd + 22 + comment_len]
    return entries, comment


def _local_header(buf: bytes, offset: int) -> dict:
    """Разбор локального заголовка записи zip."""
    (sig, ver, flags, comp, mtime, mdate, crc, csize, usize, nlen, elen) = \
        struct.unpack("<IHHHHHIIIHH", buf[offset:offset + 30])
    if sig != _LOCAL_SIG:
        raise RuntimeError("повреждён локальный заголовок zip")
    start = offset + 30
    return {
        "ver": ver, "flags": flags, "comp": comp, "mtime": mtime, "mdate": mdate,
        "crc": crc, "csize": csize, "usize": usize,
        "name": buf[start:start + nlen],
        "extra": buf[start + nlen:start + nlen + elen],
        "data_start": start + nlen + elen,
    }


def _build_archive_with_part(source_bytes: bytes, part_name: str,
                             new_part_data: bytes) -> bytes:
    """Скопировать архив, подменив ровно одну часть (без пересжатия прочих)."""
    entries, comment = _parse_central(source_bytes)
    by_offset = sorted(entries, key=lambda item: item["header_offset"])

    crc = zlib.crc32(new_part_data) & 0xFFFFFFFF
    compressor = zlib.compressobj(6, zlib.DEFLATED, -15)  # raw deflate для zip
    compressed = compressor.compress(new_part_data) + compressor.flush()

    out = bytearray()
    new_offsets: dict[str, int] = {}
    for item in by_offset:
        name = item["name"]
        old_offset = item["header_offset"]
        local = _local_header(source_bytes, old_offset)
        if local["flags"] & 0x08:
            raise RuntimeError("zip с data descriptor не поддерживается")
        end = local["data_start"] + local["csize"]

        if name != part_name:
            new_offsets[name] = len(out)
            out += source_bytes[old_offset:end]
            continue

        new_offsets[name] = len(out)
        out += struct.pack(
            "<IHHHHHIIIHH", _LOCAL_SIG, local["ver"], 0, 8,
            local["mtime"], local["mdate"], crc,
            len(compressed), len(new_part_data),
            len(local["name"]), len(local["extra"]))
        out += local["name"] + local["extra"] + compressed

    cd_offset = len(out)
    for item in entries:
        record = bytearray(item["record"])
        name = item["name"]
        struct.pack_into("<I", record, 42, new_offsets[name])
        if name == part_name:
            struct.pack_into("<I", record, 16, crc)
            struct.pack_into("<I", record, 20, len(compressed))
            struct.pack_into("<I", record, 24, len(new_part_data))
        out += record
    cd_size = len(out) - cd_offset

    out += struct.pack("<IHHHHIIH", _EOCD_SIG, 0, 0, len(entries), len(entries),
                       cd_size, cd_offset, len(comment))
    out += comment
    return bytes(out)


def substitute_summary_date_in_archive(source_bytes: bytes, sheet_xml_name: str,
                                       new_sheet_xml: str,
                                       date_ref: str = "X12",
                                       date_style: str | None = None) -> bytes:
    """Дата над шапкой таблицы + одна финальная сборка архива.

    date_ref — ячейка «в строке сразу над шапкой, первая колонка блока
    вставки» (для контрольного файла X12). Прежние ячейки с подписью
    «База актуальна на» (если были, например B1) удаляются.

    Возвращает bytes готового .xlsm; все части, кроме sheet_xml_name,
    остаются байт-в-байт.
    """
    t_all = time.perf_counter()
    date_text = _summary_date_text()
    new_sheet_xml, removed = _strip_date_cells(new_sheet_xml)
    if removed:
        print(f"[enrich] убраны прежние ячейки даты: {removed}", flush=True)
    new_sheet_xml = _put_cell(new_sheet_xml, date_ref,
                              _date_cell_xml(date_ref, date_text, date_style))
    print(f"[enrich] дата в {date_ref}: «{date_text}»", flush=True)

    t0 = time.perf_counter()
    payload = _build_archive_with_part(source_bytes, sheet_xml_name,
                                       new_sheet_xml.encode("utf-8"))
    print(f"[enrich] сборка архива (без пересжатия частей): "
          f"{time.perf_counter() - t0:.2f} с, "
          f"{len(source_bytes) / 1048576:.2f} МБ -> {len(payload) / 1048576:.2f} МБ",
          flush=True)
    print(f"[enrich] [TIMING] дата+сборка: {time.perf_counter() - t_all:.2f} с",
          flush=True)
    return payload
