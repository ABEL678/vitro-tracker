# -*- coding: utf-8 -*-
"""
[TIMING] Аудиторский бенчмарк enrich-пути «Добавить статусы СО и ВОР».

Строит синтетический файл-двойник «Статусы работ по выдаче ВОР»:
  - лист «СВОК»: сводный блок 3–8, шапка в строке 13 («Шифр РД» в C),
    данные с строки 16 (2000 комплектов), колонка T со статусом ВОР;
  - «раздувание»: пустые стилизованные строки до N_INFLATED
    (ws.max_row >> реальных данных — патология реального файла 6,6 МБ);
  - растянутые объединения (MERGES=1/0 — изоляция их стоимости).

Каждый этап замеряется отдельно в стиле проекта [TIMING].
"""
import gc
import io
import os
import re
import resource
import time
import zipfile

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.cell_range import CellRange

N_KITS = int(os.environ.get("BENCH_KITS", "2000"))
N_INFLATED = int(os.environ.get("BENCH_INFLATED", "600000"))
MERGES = os.environ.get("BENCH_MERGES", "1") == "1"
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(SCRIPTS, f"bench_data_m{int(MERGES)}.xlsx")


def tmark(label: str, t0: float) -> None:
    dt = time.perf_counter() - t0
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(f"[TIMING] bench: {label}: {dt:.2f} сек (RSS {rss:.0f} МБ)",
          flush=True)


# ---------------------------------------------------------------------------
# 1. Сборка синтетического файла
# ---------------------------------------------------------------------------
def build_base() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "СВОК"

    thin = Side(style="thin")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for r in range(3, 9):  # сводный блок 3–8
        ws.cell(row=r, column=1, value=f"Сводная строка {r}")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)

    headers = ["№", "Наименование комплекта", "Шифр РД", "Дисциплина",
               "Раздел", "Марка", "Здание, Сооружение, Корпус",
               "Ревизия", "Дата выдачи", "Примечание 1", "Примечание 2",
               "Примечание 3", "Примечание 4", "Примечание 5",
               "Примечание 6", "Примечание 7", "Примечание 8",
               "Примечание 9", "Примечание 10", "Текущий статус ВОР"]
    header_row = 13
    for j, name in enumerate(headers, start=1):
        c = ws.cell(row=header_row, column=j, value=name)
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="D9E1F2")
        c.border = border

    first_data = 16
    for i in range(N_KITS):
        r = first_data + i
        ws.cell(row=r, column=1, value=i + 1)
        ws.cell(row=r, column=2,
                value=f"Комплект оборудования и материалов, позиция {i + 1}, "
                      f"объект АТ, площадка Лахта, ревизия 01")
        ws.cell(row=r, column=3, value=f"АТ-РД-01.02-{i:04d}-СВ-01")
        ws.cell(row=r, column=4, value="ОВ" if i % 3 else "АР")
        ws.cell(row=r, column=5, value=f"Раздел {i % 12 + 1}")
        ws.cell(row=r, column=6, value="СВ")
        ws.cell(row=r, column=7, value="Корпус 1")
        ws.cell(row=r, column=8, value="01")
        ws.cell(row=r, column=20,
                value="Не выдается" if i % 7 == 0 else "Выдается")
        for j in range(1, 21):  # вся таблица в рамках
            ws.cell(row=r, column=j).border = border

    for j in range(1, 21):  # шаблонная стилизованная строка 2020
        c = ws.cell(row=2020, column=j)
        c.border = border
        c.alignment = Alignment(vertical="center")

    if MERGES:  # растянутые объединения (патология реального файла)
        ws.merge_cells(start_row=2020, start_column=20, end_row=N_INFLATED,
                       end_column=20)
        ws.merge_cells(start_row=2020, start_column=19, end_row=N_INFLATED,
                       end_column=19)

    ws2 = wb.create_sheet("Данные2")  # средний служебный лист
    for r in range(1, 5001):
        for j in range(1, 9):
            ws2.cell(row=r, column=j, value=f"значение {r}-{j}")
    ws3 = wb.create_sheet("Свод")
    ws3["A1"] = "Свод по объекту"
    for j in range(1, 6):
        ws3.cell(row=2, column=j, value=f"Колонка {j}")

    buf = io.BytesIO()
    wb.save(buf)
    del wb, ws, ws2, ws3
    gc.collect()
    return buf.getvalue()


def inflate(base: bytes) -> None:
    """Вставка пустых стилизованных строк правкой XML внутри zip."""
    src = zipfile.ZipFile(io.BytesIO(base))
    sheet_xml = src.read("xl/worksheets/sheet1.xml").decode("utf-8")

    m = re.search(r'<row r="2020".*?</row>', sheet_xml, re.S)
    row_tpl = m.group(0)
    cells_tpl = []
    for c_m in re.finditer(r'<c r="([A-Z]+)2020"((?: [a-zA-Z]+="[^"]*")*)/>',
                           row_tpl):
        cells_tpl.append((c_m.group(1), c_m.group(2)))

    rows = []
    for r in range(2021, N_INFLATED + 1):
        cells = "".join(f'<c r="{col}{r}"{attrs}/>' for col, attrs in cells_tpl)
        rows.append(f'<row r="{r}" spans="1:20">{cells}</row>')
    new_xml = sheet_xml.replace("</sheetData>", "".join(rows) + "</sheetData>")
    new_xml = re.sub(r'<dimension ref="[^"]+"/>',
                     f'<dimension ref="A1:T{N_INFLATED}"/>', new_xml, count=1)

    with zipfile.ZipFile(open(PATH, "wb"), "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.namelist():
            data = src.read(item)
            if item == "xl/worksheets/sheet1.xml":
                data = new_xml.encode("utf-8")
            dst.writestr(item, data)
    src.close()


# ---------------------------------------------------------------------------
# 2. Модели этапов
# ---------------------------------------------------------------------------
def detect_sheet_ro(source: bytes) -> str:
    """Новый путь: динамический поиск листа на read_only-workbook."""
    wb = load_workbook(io.BytesIO(source), read_only=True)
    try:
        for name in wb.sheetnames:
            if "свок" in name.lower():
                return name
        for name in wb.sheetnames:  # шапка «Шифр РД» в колонке C
            ws = wb[name]
            limit = min(int(ws.max_row or 80), 80)
            for row in ws.iter_rows(min_row=1, max_row=limit,
                                    min_col=3, max_col=3, values_only=True):
                v = row[0]
                if v and "шифр" in str(v).lower():
                    return name
        return ""
    finally:
        wb.close()


def cell_has_value(v) -> bool:
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, float):
        return v == v
    return True


def scan_layout(ws):
    """ОДИН проход по ws._cells: границы + последняя строка по колонкам."""
    last_row = last_col = 0
    col_last = {}
    for (row, col), cell in ws._cells.items():
        if not cell_has_value(cell.value):
            continue
        if row > last_row:
            last_row = row
        if col > last_col:
            last_col = col
        if row > col_last.get(col, 0):
            col_last[col] = row
    return max(last_row, 1), max(last_col, 1), col_last


def main() -> None:
    print(f"[TIMING] bench: конфигурация: комплектов={N_KITS}, "
          f"раздутых строк={N_INFLATED}, объединения={MERGES}", flush=True)

    if not os.path.exists(PATH):
        t0 = time.perf_counter()
        base = build_base()
        tmark("сборка базового файла (openpyxl)", t0)
        t0 = time.perf_counter()
        inflate(base)
        tmark("вставка раздутых строк в XML", t0)
    print(f"[TIMING] bench: файл {os.path.basename(PATH)}: "
          f"{os.path.getsize(PATH) / 1048576:.2f} МБ", flush=True)

    source = open(PATH, "rb").read()

    # --- Новый путь: read_only-детект листа ---
    t0 = time.perf_counter()
    sheet = detect_sheet_ro(source)
    tmark(f"read_only: открытие + поиск листа «{sheet or '—'}» (новый путь)",
          t0)

    # --- read_only: поток данных листа (значения, без стилей) ---
    t0 = time.perf_counter()
    wb_ro = load_workbook(io.BytesIO(source), read_only=True)
    ws_ro = wb_ro[sheet]
    n_vals = empty_tail = 0
    for row in ws_ro.iter_rows(min_row=14, min_col=1, max_col=20,
                               values_only=True):
        if row[2] is None or str(row[2]).strip() == "":
            empty_tail += 1
            if empty_tail > 200:
                break
            continue
        empty_tail = 0
        n_vals += 1
    wb_ro.close()
    tmark(f"read_only: поток строк данных ({n_vals} шифров, "
          f"ранняя остановка)", t0)

    # --- Текущий путь: обычное открытие workbook ---
    t0 = time.perf_counter()
    wb = load_workbook(io.BytesIO(source), read_only=False)
    tmark("ОТКРЫТИЕ workbook обычный режим (текущий код)", t0)
    ws = wb["СВОК"]
    n_merged_cells = sum(
        rng.max_row - rng.min_row + 1 for rng in ws.merged_cells.ranges)
    print(f"[TIMING] bench: ws.max_row={ws.max_row}, "
          f"ws.max_column={ws.max_column}, ячеек={len(ws._cells)}, "
          f"объединений={len(ws.merged_cells.ranges)} "
          f"(~{n_merged_cells} MergedCell)", flush=True)

    # --- Границы: два прохода (текущий код) против одного (предложение) ---
    t0 = time.perf_counter()
    lr, lc = None, None
    for (row, col), cell in ws._cells.items():
        if not cell_has_value(cell.value):
            continue
        if row > (lr or 0):
            lr = row
        if col > (lc or 0):
            lc = col
    tmark("границы листа — проход 1 из 2 (текущий код)", t0)

    t0 = time.perf_counter()
    last = 13
    for (row, c), cell in ws._cells.items():
        if c != 3 or row < 14:
            continue
        if cell_has_value(cell.value) and row > last:
            last = row
    tmark("последняя строка данных — проход 2 из 2 (текущий код)", t0)

    t0 = time.perf_counter()
    lr2, lc2, col_last = scan_layout(ws)
    last2 = max(col_last.get(3, 0), 13)
    tmark("границы + последняя строка ОДНИМ проходом (предложение)", t0)
    assert (lr, lc, last) == (lr2, lc2, last2), "расхождение сканов!"

    # --- Поиск шапки (iter_rows 50 строк) ---
    t0 = time.perf_counter()
    kit_col = kit_row = None
    for row in ws.iter_rows(min_row=1, max_row=50, max_col=lc):
        for cell in row:
            if cell.value and "шифр" in str(cell.value).lower():
                kit_col, kit_row = cell.column, cell.row
                break
        if kit_col:
            break
    tmark("поиск шапки (iter_rows 1..50)", t0)

    # --- «Не выдается» по колонке T ---
    t0 = time.perf_counter()
    not_issued = set()
    for row in ws.iter_rows(min_row=kit_row + 2, max_row=last + 1,
                            min_col=20, max_col=20):
        cell = row[0]
        if cell.value and "не выд" in str(cell.value).lower():
            not_issued.add(cell.row)
    tmark(f"сбор признака «Не выдается» ({len(not_issued)} строк)", t0)

    # --- Мэтчинг с СВОК: индекс витрины ---
    t0 = time.perf_counter()
    sovr_rows = [{
        "complex": f"АТ-РД-01.02-{i:04d}-СВ-01",
        "sheet_number": "СО" if i % 2 else "ВР",
        "revision": "01", "status": "A",
        "send_date": "2026-11-01", "status_date": "2026-11-20",
        "workflow_id": 100500 + i,
    } for i in range(4000)]
    sovr_data = pd.DataFrame(sovr_rows)
    sovr_index = {}
    for _, row in sovr_data.iterrows():
        sovr_index[(row["complex"], row["sheet_number"])] = {
            "revision": "01", "status": "A", "send_date": "01.11.2026",
            "status_date": "20.11.2026", "workflow_id": "100500"}
    tmark(f"мэтчинг с СВОК: индекс витрины ({len(sovr_index)} записей)", t0)

    # --- Вставка строки шапки + сдвиг объединений (текущий код) ---
    t0 = time.perf_counter()
    header_merge_row = kit_row - 1
    moved = sorted(((r, c) for (r, c) in ws._cells
                    if header_merge_row <= r <= lr), reverse=True)
    for row, col in moved:
        ws._move_cell(row, col, 1, 0)
    src_merges = [CellRange(str(rng)) for rng in ws.merged_cells.ranges]
    ws.merged_cells.ranges.clear()
    for cr in src_merges:
        if cr.min_row >= header_merge_row:
            cr.shift(row_shift=1)
        elif cr.max_row >= header_merge_row:
            cr.max_row += 1
        ws.merged_cells.ranges.add(cr)
    tmark(f"вставка строки шапки ({len(moved)} ячеек, "
          f"{len(src_merges)} объединений)", t0)

    # --- Заполнение и форматирование колонок СО/ВР ---
    thin = Side(style="thin")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    t0 = time.perf_counter()
    col_start_so, col_start_vr = lc + 1, lc + 6
    fields = ["revision", "status", "send_date", "status_date", "workflow_id"]
    for row_idx in range(kit_row + 2, last + 2):
        code = ws.cell(row=row_idx, column=kit_col).value
        if not code:
            continue
        code_str = str(code).strip()
        for i, field in enumerate(fields):
            ws.cell(row=row_idx, column=col_start_so + i,
                    value=sovr_index.get((code_str, "СО"), {}).get(field, ""))
        for i, field in enumerate(fields):
            ws.cell(row=row_idx, column=col_start_vr + i,
                    value=sovr_index.get((code_str, "ВР"), {}).get(field, ""))
        for col in list(range(col_start_so, col_start_so + 5)) + \
                list(range(col_start_vr, col_start_vr + 5)):
            c = ws.cell(row=row_idx, column=col)
            c.border = border
            c.alignment = Alignment(horizontal="center", vertical="center")
    tmark(f"заполнение и форматирование СО/ВР "
          f"({(last - kit_row) * 10} ячеек)", t0)

    # --- Сохранение ---
    t0 = time.perf_counter()
    buf = io.BytesIO()
    wb.save(buf)
    tmark(f"СОХРАНЕНИЕ результата ({buf.tell() / 1048576:.2f} МБ)", t0)

    # --- Старый парсер перечня: ws.cell по всем строкам до max_row ---
    t0 = time.perf_counter()
    n_codes = 0
    for r in range(16, ws.max_row + 1):
        raw = ws.cell(row=r, column=3).value
        if raw is None or str(raw).strip() == "":
            continue
        n_codes += 1
    tmark(f"СТАРЫЙ парсер перечня: ws.cell() до max_row ({n_codes} шифров)",
          t0)
    del wb, ws, buf
    gc.collect()

    # --- Новый парсер перечня: read_only-поток с ранней остановкой ---
    t0 = time.perf_counter()
    wb_ro = load_workbook(io.BytesIO(source), read_only=True, data_only=True)
    ws_ro = wb_ro["СВОК"]
    n_ro = empty_tail = 0
    for row in ws_ro.iter_rows(min_row=16, max_row=ws_ro.max_row,
                               min_col=3, max_col=3, values_only=True):
        raw = row[0]
        if raw is None or str(raw).strip() == "":
            empty_tail += 1
            if empty_tail > 200:
                break
            continue
        empty_tail = 0
        n_ro += 1
    wb_ro.close()
    tmark(f"НОВЫЙ парсер перечня: read_only-поток ({n_ro} шифров)", t0)

    print("[TIMING] bench: ИТОГО готово", flush=True)


if __name__ == "__main__":
    main()
