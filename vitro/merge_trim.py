# -*- coding: utf-8 -*-
"""
vitro/merge_trim.py — патч 22.28: обрезка растянутых объединений ДО загрузки
и возврат их ПОСЛЕ сохранения, без правки исходного файла пользователя.

Принцип (точечная правка XML листа внутри zip):
  1. _trim_stretched_merges(data: bytes) -> (bytes, list)
     - открывает zip исходника, находит XML листа с данными (детект листа —
       тот же, что в 22.27: read_only-книга, «СВОК» в имени, затем шапка
       «Шифр РД» в колонке C);
     - читает элемент <mergeCells> на этом листе; вырезает объединения,
       чей конец существенно ниже последней строки данных
       (порог: end_row > last_data_row + 1000); вырезанные диапазоны
       возвращает списком (ref-строки в исходной нумерации);
     - собирает копию zip, в которой изменён ТОЛЬКО этот XML листа,
       остальные части архива копируются байт в байт.
  2. Обогащение выполняется на обрезанной копии существующим кодом 22.27
     без изменений (read_only-детект, один load, вставка шапки, блоки
     СО/ВОР, один save).
  3. После wb.save: открыть zip результата и дозаписать вырезанные
     объединения в XML того же листа со сдвигом +1 строка (шапка вставлена):
     изменение ref внутри существующего <mergeCells> (создать элемент,
     если пуст). Стили и sharedStrings не трогаем.
  4. Отказоустойчивость: любая ошибка на шагах 1/3 (кривой XML,
     неожиданная структура) — fallback на полный путь 22.27 без обрезки,
     причина — в лог [enrich]. Файл пользователя не портится ни при каком
     исходе.
  5. keep_vba=False при чтении .xlsm (вход), чтобы vbaProject.bin не попал
     в .xlsx-вывод — решение пользователя (см. комментарий в _trim/_restore).
  6. [TIMING]-замеры на шаги 1 и 3 добавлены в общий конвейер [enrich].
"""

import io
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from typing import List, Tuple

from openpyxl import load_workbook

# Порог «существенно ниже последней строки данных»: объединение считается
# растянутым, если его конец ниже last_data_row более чем на 1000 строк.
_MERGE_TRIM_MARGIN = 1000

# Namespace'ы OOXML для сопоставления листа и XML-части архива.
_NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_NS_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_NS_PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _sheet_xml_part(src: zipfile.ZipFile, sheet_name) -> str | None:
    """XML-часть архива (xl/worksheets/sheetN.xml) для листа sheet_name.

    Сопоставление честное: workbook.xml (имя листа → r:id) →
    workbook.xml.rels (r:id → target). Раньше брался ПЕРВЫЙ sheetN.xml:
    в книге с несколькими листами обрезка и возврат объединений могли
    попасть НЕ на тот лист (чужой лист терял объединения, данные листа
    получал их со сдвигом). None — сопоставить не удалось (обрезку
    тогда пропускаем — fallback на полный путь без правок архива).
    """
    if not sheet_name:
        return None
    try:
        wb_root = ET.fromstring(src.read("xl/workbook.xml"))
        rels_root = ET.fromstring(src.read("xl/_rels/workbook.xml.rels"))
    except Exception:  # noqa: BLE001
        return None
    targets = {}
    for rel in rels_root.iter(f"{_NS_PKG}Relationship"):
        if str(rel.get("Type", "")).endswith("/worksheet"):
            targets[rel.get("Id")] = rel.get("Target") or ""
    rid = None
    for sh in wb_root.iter(f"{_NS_MAIN}sheet"):
        if sh.get("name") == sheet_name:
            rid = sh.get(f"{_NS_R}id")
            break
    if rid is None or rid not in targets:
        return None
    target = targets[rid].lstrip("/")
    if not target.startswith("xl/"):
        target = "xl/" + target
    return target if target in src.namelist() else None


def _detect_sheet_name(source: bytes) -> str:
    """Тот же детект листа, что в 22.27: read_only-книга, «СВОК» в имени,
    затем шапка «Шифр РД» в колонке C. Возвращает имя листа или «СВОК»."""
    wb = load_workbook(io.BytesIO(source), read_only=True, data_only=True,
                       keep_vba=False)
    try:
        for name in wb.sheetnames:
            if "свок" in name.lower():
                return name
        for name in wb.sheetnames:
            ws = wb[name]
            limit = min(int(ws.max_row or 80), 80)
            for row in ws.iter_rows(min_row=1, max_row=limit,
                                    min_col=3, max_col=3, values_only=True):
                v = row[0]
                if v and "шифр" in str(v).lower():
                    return name
        return "СВОК"
    finally:
        try:
            wb.close()
        except Exception:
            pass


def _last_data_row_of_sheet_xml(sheet_xml: str) -> int:
    """Последняя строка данных по колонке с шифрами (C — 3-я колонка).

    Берём максимум r= у <c r="C..."/> и у <row r="..."/> — реальный конец
    данных, а не раздутый dimension. Если колонка C пуста — по всем ячейкам.
    """
    last = 0
    # Все строки с r= — верхняя граница по любым ячейкам
    for m in re.finditer(r'<row r="(\d+)"', sheet_xml):
        last = max(last, int(m.group(1)))
    # Ячейки колонки C (шифр РД) — приоритет
    for m in re.finditer(r'<c r="C(\d+)"', sheet_xml):
        last = max(last, int(m.group(1)))
    return last


def _parse_merge_refs(sheet_xml: str) -> List[str]:
    """Возвращает список ref-строк из <mergeCells> (например 'A1:B3')."""
    m = re.search(r'<mergeCells[^>]*>(.*?)</mergeCells>', sheet_xml,
                  re.S | re.I)
    if not m:
        return []
    inner = m.group(1)
    return re.findall(r'<mergeCell[^>]*ref="([^"]+)"', inner)


def _rebuild_merge_xml(refs: List[str]) -> str:
    """Собирает <mergeCells> из списка ref (count пересчитывается)."""
    if not refs:
        return '<mergeCells count="0"/>'
    body = "".join(f'<mergeCell ref="{r}"/>' for r in refs)
    return f'<mergeCells count="{len(refs)}">{body}</mergeCells>'


_SHEET_MAX_ROW = 1048576  # предел строк листа Excel


def _shift_merge_ref(ref: str, row_shift: int) -> str:
    """Сдвигает все строки в ref на row_shift (например A2020:T600000 →
    A2021:T600001 при row_shift=1). Колонки не трогаем.

    Строки не выходят за предел листа 1048576: объединение, растянутое
    до конца листа (S2020:S1048576), после сдвига +1 зажимается снизу
    (S2021:S1048576). Без зажима ref выходит за границу листа — вывод
    не читается ни openpyxl, ни Excel (найдено живым прогоном 22.28).
    """
    def _shift(m):
        col = m.group(1)
        row = min(int(m.group(2)) + row_shift, _SHEET_MAX_ROW)
        return f"{col}{row}"
    return re.sub(r"([A-Z]+)(\d+)", _shift, ref)


def _trim_stretched_merges(data: bytes) -> Tuple[bytes, List[str]]:
    """Шаг 1 патча 22.28: обрезка растянутых объединений ДО загрузки.

    Возвращает (обрезанная_копия_файла, список_вырезанных_ref). Если лист
    не найден или XML повреждён — возвращает (исходные байты, []), причина
    пишется в лог [enrich] вызывающей стороной.
    """
    t0 = time.perf_counter()
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
        names = src.namelist()
        sheet_name = _detect_sheet_name(data)
        # XML листа — строго по имени листа через workbook.xml → rels.
        # Первый sheetN.xml в архиве может быть чужим листом.
        sheet_xml_name = _sheet_xml_part(src, sheet_name)
        if sheet_xml_name is None:
            print(f"[enrich] [TIMING] trim: лист «{sheet_name}» не "
                  "сопоставлен с XML архива — обрезка пропущена "
                  f"(полный путь без правок) за "
                  f"{time.perf_counter() - t0:.2f} с", flush=True)
            return data, []

        sheet_xml = src.read(sheet_xml_name).decode("utf-8")
        last_data_row = _last_data_row_of_sheet_xml(sheet_xml)
        refs = _parse_merge_refs(sheet_xml)

        kept, trimmed = [], []
        for ref in refs:
            # Конец объединения: вторая часть ref (может быть без ':')
            if ":" in ref:
                _, end = ref.split(":", 1)
            else:
                end = ref
            m = re.match(r"[A-Z]+(\d+)", end)
            if not m:
                kept.append(ref)
                continue
            end_row = int(m.group(1))
            if end_row > last_data_row + _MERGE_TRIM_MARGIN:
                trimmed.append(ref)
            else:
                kept.append(ref)

        if not trimmed:
            print(f"[enrich] [TIMING] trim: объединений для обрезки нет "
                  f"({len(refs)} шт., last_data_row={last_data_row}) за "
                  f"{time.perf_counter() - t0:.2f} с", flush=True)
            return data, []

        new_xml = sheet_xml.replace(
            _rebuild_merge_xml(refs),
            _rebuild_merge_xml(kept),
            1,
        )
        if new_xml == sheet_xml:
            # Шаблон замены не совпал (нестандартное форматирование XML):
            # молча вырезать объединения нельзя — работаем без обрезки.
            print("[enrich] [TIMING] trim: замена mergeCells не "
                  "применилась — обрезка пропущена, fallback на полный "
                  "путь 22.27", flush=True)
            return data, []

        out_buf = io.BytesIO()
        with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in names:
                chunk = src.read(item)
                if item == sheet_xml_name:
                    chunk = new_xml.encode("utf-8")
                dst.writestr(item, chunk)
        src.close()

        print(f"[enrich] [TIMING] trim: вырезано {len(trimmed)} объединений "
              f"(last_data_row={last_data_row}) за "
              f"{time.perf_counter() - t0:.2f} с", flush=True)
        return out_buf.getvalue(), trimmed
    except Exception as exc:  # noqa: BLE001
        import traceback
        print(f"[enrich] trim: ошибка обрезки ({exc})\n"
              f"{traceback.format_exc()}"
              f"fallback на полный путь 22.27 за "
              f"{time.perf_counter() - t0:.2f} с", flush=True)
        return data, []


def _restore_trimmed_merges(result: bytes, trimmed_refs: List[str],
                            sheet_name=None) -> bytes:
    """Шаг 3 патча 22.28: после wb.save дозаписать вырезанные объединения
    в XML того же листа со сдвигом +1 строка (шапка вставлена).

    Изменение ref внутри существующего <mergeCells> (создать элемент,
    если пуст). Стили и sharedStrings не трогаем. Любая ошибка — fallback
    на result без изменений, причина в лог [enrich].
    """
    if not trimmed_refs:
        return result

    t0 = time.perf_counter()
    try:
        src = zipfile.ZipFile(io.BytesIO(result))
        names = src.namelist()
        sheet_xml_name = _sheet_xml_part(src, sheet_name)
        if sheet_xml_name is None:
            # Резерв: прежнее поведение — первая sheetN.xml в архиве.
            for n in names:
                if re.match(r"xl/worksheets/sheet\d+\.xml", n):
                    sheet_xml_name = n
                    break
        if sheet_xml_name is None:
            print("[enrich] [TIMING] restore: XML листа не найден — "
                  f"возврат без объединений за {time.perf_counter() - t0:.2f} с",
                  flush=True)
            return result

        sheet_xml = src.read(sheet_xml_name).decode("utf-8")
        existing_refs = _parse_merge_refs(sheet_xml)
        # Сдвигаем вырезанные на +1 строка (шапка вставлена в 22.27)
        restored = [_shift_merge_ref(r, 1) for r in trimmed_refs]
        merged = existing_refs + restored
        new_xml = sheet_xml.replace(
            _rebuild_merge_xml(existing_refs),
            _rebuild_merge_xml(merged),
            1,
        )
        if new_xml == sheet_xml:
            print("[enrich] [TIMING] restore: замена mergeCells не "
                  "применилась — возврат без изменений", flush=True)
            return result

        out_buf = io.BytesIO()
        with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in names:
                chunk = src.read(item)
                if item == sheet_xml_name:
                    chunk = new_xml.encode("utf-8")
                dst.writestr(item, chunk)
        src.close()

        print(f"[enrich] [TIMING] restore: возвращено {len(restored)} "
              f"объединений (сдвиг +1) за "
              f"{time.perf_counter() - t0:.2f} с", flush=True)
        return out_buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        import traceback
        print(f"[enrich] restore: ошибка возврата объединений ({exc})\n"
              f"{traceback.format_exc()}"
              f"возврат без изменений за {time.perf_counter() - t0:.2f} с",
              flush=True)
        return result


# ---------------------------------------------------------------------------
#  Обёртка конвейера (шаг 2 — существующий код 22.27 без изменений)
# ---------------------------------------------------------------------------
def enrich_with_merge_trim(source_bytes: bytes, sheet_name: str,
                           sovr_data, is_xlsm: bool, wb=None,
                           progress=None) -> dict:
    """Полный путь 22.28: обрезка → обогащение 22.27 → возврат объединений.

    КОНТРАКТ ВОЗВРАТА (ровно как у _enrich_pipeline 22.27, вызывающий код
    в add_statuses читает result.get(...)):
      - ошибка            → {"error": "..."}
      - листы не найдены  → {"sheets": [...]}
      - успех             → {"payload": <bytes>, "sheet": <str>}

    bytes/кортежи наружу не возвращаются никогда: restore выполняется
    ВНУТРИ обёртки после wb.save и меняет только "payload"; контракт
    остаётся словарём. Любая ошибка на шагах 1/3 — fallback на полный
    путь 22.27 без обрезки, причина в лог [enrich].

    - keep_vba=False при чтении .xlsm (вход): vbaProject.bin не должен
      попасть в .xlsx-вывод (решение пользователя).

    - ``progress`` — необязательный словарь-телеграф этапа (как в
      _enrich_pipeline 22.27): статус в главном потоке живёт, а не
      застывает на «Открываем файл…».
    """
    from vitro.ui.so_vr import (  # существующий код 22.27
        _detect_sheet_in_workbook, _enrich_svok_excel)

    # Шаг 1: обрезка (на копии, исходник не трогаем)
    t0 = time.perf_counter()
    trimmed_source, trimmed_refs = _trim_stretched_merges(source_bytes)
    if trimmed_source is not source_bytes:
        print(f"[enrich] [TIMING] trim: {time.perf_counter() - t0:.2f} с",
              flush=True)

    # Шаг 2: обогащение. Вызываем ТОТ ЖЕ контракт, что и _enrich_pipeline
    # 22.27: dict {"error"|"sheets"|"payload","sheet"}, bytes наружу не выходят.
    # _enrich_svok_excel возвращает dict; обёртка не делает второй проход.
    t0 = time.perf_counter()
    if wb is None:
        wb = load_workbook(io.BytesIO(trimmed_source), read_only=False,
                           keep_vba=False, rich_text=False)

    # Контрольная проверка 22.28: детект листа вернулся в контракт.
    # e8a275b перевёл поток с _enrich_pipeline на эту обёртку, но детект
    # (_find_kits_sheet по шапке «Шифр РД») потерялся: None уходил прямо
    # в _enrich_svok_excel (fallback только по «свок» в имени листа), а
    # обещанная докстрингом ветка {"sheets": […]} становилась
    # недостижимой. Логика — ровно как в _enrich_pipeline 22.27.
    if sheet_name is None:
        sheet_name, sheets = _detect_sheet_in_workbook(wb)
        if sheet_name is None and sheets:
            return {"sheets": sheets}
        sheet_name = sheet_name or "СВОК"

    if progress is not None:
        progress["stage"] = "Добавляем статусы СО и ВОР…"

    try:
        enriched = _enrich_svok_excel(trimmed_source, sheet_name, sovr_data,
                                      is_xlsm, wb=wb)
    except Exception as exc:  # noqa: BLE001
        import traceback
        print(f"[enrich] enrich (22.27): ошибка обогащения ({exc})\n"
              f"{traceback.format_exc()}"
              f"fallback на полный путь 22.27", flush=True)
        # Полный путь без обрезки (исходник, не обрезанная копия)
        try:
            wb_full = load_workbook(io.BytesIO(source_bytes), read_only=False,
                                    keep_vba=False, rich_text=False)
            enriched = _enrich_svok_excel(source_bytes, sheet_name, sovr_data,
                                          is_xlsm, wb=wb_full)
        except Exception as exc2:  # noqa: BLE001
            import traceback
            print(f"[enrich] fallback 22.27: ошибка полного пути ({exc2})\n"
                  f"{traceback.format_exc()}"
                  f"возврат error-словаря", flush=True)
            return {"error": f"Обогащение не выполнено: {exc2}"}
    print(f"[enrich] [TIMING] enrich (22.27): "
          f"{time.perf_counter() - t0:.2f} с", flush=True)

    # Нормализация: если вдруг вернулась не dict (старая версия) — один
    # fallback на исходнике, не на обрезанной копии. Второй проход не делаем.
    if not isinstance(enriched, dict):
        print("[enrich] _enrich_svok_excel вернула не dict "
              f"({type(enriched).__name__}) — fallback на полный путь 22.27",
              flush=True)
        try:
            wb_full = load_workbook(io.BytesIO(source_bytes), read_only=False,
                                    keep_vba=False, rich_text=False)
            enriched = _enrich_svok_excel(source_bytes, sheet_name, sovr_data,
                                          is_xlsm, wb=wb_full)
        except Exception as exc2:  # noqa: BLE001
            import traceback
            print(f"[enrich] fallback 22.27 (не dict): ошибка ({exc2})\n"
                  f"{traceback.format_exc()}"
                  f"возврат error-словаря", flush=True)
            return {"error": f"Обогащение не выполнено: {exc2}"}
        if not isinstance(enriched, dict):
            # Крайний fallback: оборачиваем байты в контракт успеха (один раз)
            enriched = {"payload": enriched if isinstance(enriched, bytes)
                        else source_bytes, "sheet": sheet_name}

    # Шаг 3: возврат вырезанных объединений — ТОЛЬКО для успешного payload
    if isinstance(enriched, dict) and "payload" in enriched and trimmed_refs:
        t0 = time.perf_counter()
        enriched["payload"] = _restore_trimmed_merges(
            enriched["payload"], trimmed_refs, sheet_name)
        print(f"[enrich] [TIMING] restore: "
              f"{time.perf_counter() - t0:.2f} с", flush=True)

    return enriched
