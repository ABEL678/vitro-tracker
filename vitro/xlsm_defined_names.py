# -*- coding: utf-8 -*-
"""Проверка имён книги (definedNames) на конфликт со встроенными именами Excel.

Причина диалога «Имя не может совпадать со встроенным именем. Старое имя:
Print_Titles»: в книге есть пользовательское definedName, чьё имя совпадает
со встроенным (печать заголовков, область печати и т.п.). Excel хранит
встроенные имена с префиксом «_xlnm.»; лишняя копия БЕЗ префикса при том же
localSheetId и даёт предупреждение при открытии.

Модуль только читает xl/workbook.xml и ничего не меняет: обогащение по
правилам проекта переносит workbook.xml байт-в-байт (новые имена не
создаются, существующие не удаляются).
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET

_NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

# Встроенные имена Excel без служебного префикса (нижний регистр).
BUILTIN_NAMES = {
    "print_titles", "print_area", "filter_database", "consolidate_area",
    "criteria", "extract", "database", "sheet_title", "autofilter",
    "recursive", "sheet_print_area",
}


def _sheet_names(root) -> list[str]:
    return [sh.get("name") or "" for sh in root.iter(f"{_NS_MAIN}sheet")]


def find_builtin_name_conflicts(source_bytes: bytes) -> list[dict]:
    """Список конфликтов: [{"name", "scope", "text"}].

    Конфликт — definedName, имя которого (без префикса «_xlnm.») совпадает
    со встроенным именем Excel. Ничего не пишет в файл.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(source_bytes)) as z:
            xml = z.read("xl/workbook.xml")
    except (zipfile.BadZipFile, KeyError):
        return []

    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []

    sheets = _sheet_names(root)
    conflicts: list[dict] = []
    for node in root.iter(f"{_NS_MAIN}definedName"):
        name = (node.get("name") or "").strip()
        base = re.sub(r"^_xlnm\.", "", name, flags=re.I).lower()
        if not base or base not in BUILTIN_NAMES:
            continue
        if name.lower().startswith("_xlnm."):
            continue  # штатное встроенное имя — не трогаем
        local = node.get("localSheetId")
        if local is not None and local.isdigit() and int(local) < len(sheets):
            scope = sheets[int(local)]
        else:
            scope = "вся книга"
        conflicts.append({
            "name": name,
            "scope": scope,
            "text": (node.text or "").strip(),
        })
    return conflicts
