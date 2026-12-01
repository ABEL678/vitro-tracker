# -*- coding: utf-8 -*-
"""Выбор sheetN.xml листа с основной таблицей перечня комплектов.

Порядок:
1) если имя листа задано — честное сопоставление лист → XML части
   (workbook.xml + rels), с нормализацией имени;
2) иначе — структурный выбор: лист, где детектируется шапка с «шифр РД»
   и есть строки данных (титульные/легенды и скрытые листы проигрывают);
3) последний резерв — лист с самой широкой строкой.
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET

_NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_NS_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_NS_RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

_SHEET_PART_RE = re.compile(r"xl/worksheets/sheet\d+\.xml$")


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").replace("\xa0", " ")
                  .strip().lower())


def _sheet_parts(src: zipfile.ZipFile) -> dict[str, str]:
    """{имя листа: часть архива} по workbook.xml + rels."""
    try:
        wb = ET.fromstring(src.read("xl/workbook.xml"))
        rels = ET.fromstring(src.read("xl/_rels/workbook.xml.rels"))
    except (KeyError, ET.ParseError):
        return {}
    targets = {rel.get("Id"): (rel.get("Target") or "")
               for rel in rels.iter(f"{_NS_REL}Relationship")}
    result: dict[str, str] = {}
    for sheet in wb.iter(f"{_NS_MAIN}sheet"):
        rid = sheet.get(f"{_NS_RID}id")
        target = targets.get(rid, "").lstrip("/")
        if target and not target.startswith("xl/"):
            target = "xl/" + target
        if target:
            result[sheet.get("name") or ""] = target
    return result


def _map_by_name(src: zipfile.ZipFile, sheet_name: str) -> str | None:
    wanted = _norm(sheet_name)
    for name, part in _sheet_parts(src).items():
        if _norm(name) == wanted and part in src.namelist():
            return part
    return None


def _load_shared(src: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in src.namelist():
        return []
    xml = src.read("xl/sharedStrings.xml").decode("utf-8", "replace")
    return [re.sub(r"<[^>]+>", "", item)
            for item in re.findall(r"<si>(.*?)</si>", xml, re.S)]


def _detect_part(src: zipfile.ZipFile, part: str, shared: list[str]) -> bool:
    """Есть ли на листе шапка с шифром РД и строки данных."""
    from vitro.xlsm_detect import detect_table

    try:
        xml = src.read(part).decode("utf-8", "replace")
        info = detect_table(xml, shared)
    except (RuntimeError, KeyError, UnicodeDecodeError):
        return False
    return info.last_data_row > info.header_row


def sheet_name_for_part(source_bytes: bytes, part: str | None) -> str:
    """Имя листа для части архива (для отчёта и имени файла)."""
    if not part:
        return ""
    try:
        with zipfile.ZipFile(io.BytesIO(source_bytes)) as src:
            for name, target in _sheet_parts(src).items():
                if target == part:
                    return name
    except (zipfile.BadZipFile, KeyError):
        pass
    return ""


def find_table_sheet(source_bytes: bytes,
                     sheet_name: str | None = None
                     ) -> tuple[str | None, str | None]:
    """(часть архива, уже прочитанный XML листа) для основной таблицы.

    XML возвращается, если лист пришлось прочитать для детекта — тогда
    вызывающий код не распаковывает 90+ МБ второй раз. Если лист
    сопоставлен по имени, XML не читается (None).
    """
    from vitro.xlsm_detect import detect_table

    with zipfile.ZipFile(io.BytesIO(source_bytes)) as src:
        names = src.namelist()
        sheets = [n for n in names if _SHEET_PART_RE.search(n)]
        if not sheets:
            return None, None

        if sheet_name:
            mapped = _map_by_name(src, sheet_name)
            if mapped:
                return mapped, None

        shared = _load_shared(src)
        for part in sheets:
            try:
                xml = src.read(part).decode("utf-8", "replace")
                detect_table(xml, shared)
            except (RuntimeError, KeyError, UnicodeDecodeError):
                continue
            return part, xml

        # Резерв: лист с самой широкой строкой (детект шапки не сработал).
        from vitro.xlsm_detect import iter_cells, iter_rows

        best_part, best_width, best_xml = None, 0, None
        for part in sheets:
            try:
                xml = src.read(part).decode("utf-8", "replace")
            except UnicodeDecodeError:
                continue
            width = 0
            for count, (_rid, _attrs, body, _s, _e) in enumerate(iter_rows(xml)):
                if count > 800:
                    break
                if not body:
                    continue
                width = max(width, sum(1 for _ in iter_cells(body)))
            if width > best_width:
                best_part, best_width, best_xml = part, width, xml
        return best_part or sheets[0], best_xml


def pick_sheet_xml_for_table(source_bytes: bytes,
                             sheet_name: str | None = None) -> str | None:
    """Часть архива с основной таблицей (не титульный лист)."""
    with zipfile.ZipFile(io.BytesIO(source_bytes)) as src:
        names = src.namelist()
        sheets = [n for n in names if _SHEET_PART_RE.search(n)]
        if not sheets:
            return None

        if sheet_name:
            mapped = _map_by_name(src, sheet_name)
            if mapped:
                return mapped

        shared = _load_shared(src)
        for part in sheets:
            if _detect_part(src, part, shared):
                return part

        # Резерв: лист с самой широкой строкой (детект шапки не сработал).
        from vitro.xlsm_detect import iter_cells, iter_rows

        best_part, best_width = None, 0
        for part in sheets:
            try:
                xml = src.read(part).decode("utf-8", "replace")
            except UnicodeDecodeError:
                continue
            width = 0
            for count, (_rid, _attrs, body, _s, _e) in enumerate(iter_rows(xml)):
                if count > 800:
                    break
                if not body:
                    continue
                width = max(width, sum(1 for _ in iter_cells(body)))
            if width > best_width:
                best_part, best_width = part, width
        return best_part or sheets[0]
