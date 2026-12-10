# vitro/ui/plan.py
"""
📅 План выдачи комплектов — планирование выдачи РД Заказчику.

Формирует план выдачи ВСЕХ комплектов (загруженных в Витро и планируемых
к загрузке) на основании вводных данных:
  - «Ведомость основных комплектов» (Excel) — шифр, наименование, статус,
    срок готовности.
  - «Ведомости чертежей каждого комплекта» (Excel) — номер листа,
    наименование, плановая дата. Поддерживаются как шаблон, так и реальные
    регистры «Комплекты чертежей» (ШИФР / Тип чертежа / Номер листа /
    Название листа / Шифр листа, шапки комплектов, приложения без шифра,
    латинские двойники в шифрах).

Структура вкладки (сверху вниз):
  1. Фильтры — единый стандарт (как в «Сводке по проекту»).
  2. 📆 Период «с / по» — сразу под фильтрами; применяется к сводной
     таблице (по «Сроку готовности» комплекта) и к детальному плану
     по листам (по «Плановой дате» листа).
  3. 🎯 Бублики — сразу после фильтров и периода, ДО таблиц
     (патч 10): «Комплектов всего/план» и «Листов всего/план» по
     всему отфильтрованному отбору (без периода). Патч 17: стиль
     Сводки — слева бублик без легенды, справа список с маркерами
     и числами; загруженные листы разбиты по статусам A/B/C/Другие.
     «Листов всего» = max(листов по плану, УНИКАЛЬНЫХ листов в
     Витро) — листы комплектов без ведомостей не теряются; при
     превышении показывается «сверх плана».
  4. 📋 «Сводный план готовности комплектов и количества выданных
     листов» (патч 10 — переименована): группировка
     «Дисциплина → Раздел» строками-заголовками (как в Сводке),
     внутри групп — комплекты; колонки: шифр, наименование,
     дисциплина, раздел (патч 17), общий статус, листов в Витро,
     листов (план), срок готовности (редактируемый); внизу — строка
     «ИТОГО» с суммами.
  5. 🗓 Детальный план по листам комплекта — ПОЛНОЕ объединение
     ведомости (plan_drawings) и Витро (documents) по паре
     «комплект + номер листа» (патч 23): строки ведомости как и были
     («В ведомости» = «Да»), листы Витро, которых в ведомости нет,
     добавляются отдельными строками. Патч 24: строки-«шапки»
     ведомости (пустой номер листа) в план не идут; если у комплекта
     в ведомости только «шапки», его листы Витро помечаются
     «Да (комплект)», остальные — «Нет». Колонки: дисциплина,
     раздел, комплект, номер и ПОЛНЫЙ ШИФР листа (патч 12: «Шифр
     листа» = шифр комплекта + номер, например АТ-РД-СМИК-0-00-10),
     наименование, плановая дата, фактическая дата, статус выдачи
     («Выдан» — есть фактическая дата, «Планируется» — нет) и статус
     листа в Витро (A/B/C/И/Аннулировано).
  6. 📥 Выгрузка в Excel — кнопка: лист «Листы»
     (таблица выше) + «Параметры выгрузки», с учётом фильтров
     и выбранного периода.
  7. 📥 Вводные данные — импорт ведомостей Excel (свёрнут),
     «⚠️ Замечания последней загрузки» и «📜 Журнал загрузок» —
     в самом низу вкладки (патч 17), чтобы не отодвигали рабочие
     бублики и таблицы.

Импорт (с патча 12): шифры комплектов перед записью в plan_kits
нормализуются и валидируются (_kit_code_of); чекбокс «🔄 Заменить
план» удаляет комплекты (и их чертежи), которых нет в загружаемой
ведомости, — старые записи не смешиваются с новыми (бублик
«Комплектов всего» больше не раздувается 541 вместо 471).
Бублик «Листов» считает «в Витро» тем же кодом дедупликации, что
и Сводка (с патча 13 — sheets.dedup_document_rows): файлы с пустым
sheet_number — отдельные листы (пример СМИК: 44, а не 33).

Патч 13:
  1. МУСОРНЫЕ КОМПЛЕКТЫ отсекаются и со стороны Витро: _build_overview
     пропускает шифры, не проходящие is_valid_kit_code («АТ-РД-КЖ1,2-С-П2.3.ВР»
     с запятыми/точками больше не попадают в таблицу и бублик как
     «Только в Витро»); _prune_plan_kits удаляет такой исторический
     мусор из plan_kits даже без «Заменить план».
  2. СЧЁТ ЛИСТОВ ОДИН НА ВСЮ ВКЛАДКУ: _vitro_sheet_counts считает
     через sheets.dedup_document_rows (тот же код, что и Сводка) —
     варианты написания шифра из Витро (латиница/пробелы) склеиваются,
     СМИК = 44, а не 33; _vitro_sheet_dates нормализует ключи.
  3. ЗАМЕЧАНИЯ ПАРСЕРА не пропадают: список хранится в
     st.session_state (блок «⚠️ Замечания последней загрузки» над
     вкладкой) и пишется в журнал (log) при сохранении.
  4. ШАПКИ ТХ/ЭС/АК: см. plan_xlsx.parse_drawings_workbook.
  5. «📜 ЖУРНАЛ ЗАГРУЗОК»: последние события plan_import/plan_clear
     из таблицы log (дата, строки, сообщение) — переживает F5.

Патч 17 (компоновка и бублики как в Сводке):
  1. «📥 Вводные данные», «⚠️ Замечания последней загрузки» и
     «📜 Журнал загрузок» перенесены в самый низ вкладки.
   2. Бублики «Комплектов и листов»: слева бублик, справа список
      с маркерами и числами (как в Сводке). Загруженные листы
      разбиты по статусам A/B/C/Другие — загрузчик
      _vitro_sheet_status_counts на том же дедупе документов, что
      и «Листов в Витро» (с патча 22.15 — дедуп БЕЗ отсечения
      невалидных написаний, зачёт через _vitro_claim_index):
      A + B + C + Другие = «Листов в Витро» по отбору.
  3. В «Сводный план готовности» добавлены колонки «Дисциплина»
     и «Раздел» — значения видны в каждой строке; группировка
     «Дисциплина → Раздел» строками-заголовками сохранена.

Патч 22.15 (сопоставление шифров комплекта — следствие диагностики
22.11, раунд 2):
  Сверка plan_kits.code ↔ documents.complex раньше шла только на
  равенство после _norm_complex_code, поэтому не зачитывались:
    (1) documents.complex с текстовым хвостом — «АТ-РД-КСТ2-А-00
        КОНТАКТНАЯ СЕТЬ ТРОЛЛЕЙБУСА И ТРАМВАЯ ПО ВРЕМЕННОЙ СХЕМЕ»;
    (2) ГИС-план-коды с дробной частью — «ГИС-РД-СБ-АСЗП-0-00/
        10511.25.01-АСЗП» при комплексе в базе «ГИС-РД-СБ-АСЗП-0-00».
  Единый хелпер _kit_matches_complex (рядом с _is_gis_kit) + индекс
  зачёта _vitro_claim_index: точное/нормализованное совпадение, затем
  (а) «шифр плана + пробел(ы) + не-шифровый хвост», (б) ГИС — базовая
  часть до «/», дробь ровно с одной стороны, (в) близнецы (оба
  написания невалидны, различие только в точках). Каждый комплекс
  Витро зачитывается НЕ БОЛЕЕ чем одному комплекту плана — двойного
  счёта листов нет (у пары «базовый ГИС-код + дробный вариант» листы
  уходят базовому — точное совпадение сильнее).
  _vitro_sheet_counts/_vitro_sheet_status_counts теперь дедуплицируют
  строки БЕЗ отсечения невалидных написаний (иначе хвостовые
  комплексы не доходили до сопоставления); мусор отсекается где и
  раньше: is_valid_kit_code в «Только в Витро» и валидация план-кодов
  (патч 13).

Патч 22.17 (приоритет статуса — следствие диагностики 22.11, раунд 2):
  Патч 22.11 присваивал «Передан (вне Витро)» ВСЕМ ГИС-комплектам плана
  безусловно, хотя часть из них уже загружена в Витро (в папках
  GIS_WORK лежат PDF, документы есть в documents). Теперь приоритет:
  ГИС-комплект, у которого есть хотя бы один PDF-документ в documents,
  считается «Загружен в Витро»; «Передан (вне Витро)» — только для
  ГИС без документов в базе. Наличие PDF — _vitro_pdf_complex_codes
  (расширение .pdf или реестровый «Р-NNN» из патча 22.16), зачёт
  плану — тем же хелпером сопоставления 22.15 (_kit_matches_complex →
  _vitro_claim_index). Добавление GIS_WORK в complexes (22.11) и
  приём реестровых PDF (22.16) не тронуты.

Данные плана хранятся в SQLite: plan_kits, plan_drawings (sqlite_db.py).
"""

from datetime import date, datetime

import io
import re
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd
import plotly.express as px
import streamlit as st

from vitro import exclusions, groups
from vitro.sqlite_db import (
    get_conn,
    load_plan_kits,
    load_plan_drawings,
    upsert_plan_kits,
    replace_plan_drawings_for_kits,
    update_plan_due_dates,
    clear_plan,
    log_event,
)
from vitro.sheets import dedup_document_rows, looks_like_rd_code
from vitro._cache import versioned_cache
from vitro.time_utils import MSK_TZ_NAME, TABLE_DISPLAY_FMT, db_to_msk
from vitro.ui._auth import ensure_user
from vitro.ui._utils import export_filename
from vitro.ui._filters import (
    _extract_2nd_block,
    _extract_4th_block,
    load_kit_options as _load_kit_options,
    render_standard_filters,
)
from vitro.plan_xlsx import (
    MIME_XLSX,
    build_plan_export,
    is_valid_kit_code,
    parse_drawings_workbook,
    parse_kits_workbook,
    _kit_code_of,
    _norm_complex_code,
)

# ---------------------------------------------------------------------------
#  Константы
# ---------------------------------------------------------------------------
KIT_STATUS_OPTIONS = [
    "Загружен в Витро",
    "Передан (вне Витро)",
    "Загружается (частично)",
    "План (не загружен)",
    "Только в Витро",
]

# Патч 22.11: статус ГИС-комплекта «передан вне Витро». Засчитывается
# как выполненный (наравне с «Загружено в Витро»), в «План к загрузке»
# не попадает. Других статусов не добавлять.
# Патч 22.17: статус только для ГИС-комплектов БЕЗ PDF-документов в
# базе; ГИС с документами — «Загружен в Витро» (приоритет статуса).
KIT_STATUS_PASSED = "Передан (вне Витро)"
GIS_KIT_PREFIX = "ГИС-РД-"

# Патч 22.17: реестровый PDF («Р-381») хранится в documents без
# расширения (патч 22.16) — при проверке наличия PDF он тоже PDF.
_REGISTRY_PDF_LEAF_RE = re.compile(r"^Р-\d+$")

KIT_STATUS_COLORS = {
    "Загружен в Витро":        "#2ca02c",
    "Передан (вне Витро)":     "#17becf",
    "Загружается (частично)":  "#ffdd57",
    "План (не загружен)":      "#9467bd",
    "Только в Витро":          "#1f77b4",
}

# Цвета бублика «Листы» (патч 17; уточнены патчем 18 по В3):
# статусы A/B/C — как в Сводке (summary.py SHEET_COLORS);
# «Другие статусы» — фиолетовый #9467bd (как «Готовится к загрузке»
# в Сводке), «Осталось по плану» — серый #B0BEC5 (⚪). Сверх плана —
# не категория бублика: уже входит в A/B/C/Другие, показывается
# справочной плашкой ℹ️ под бубликом.
SHEET_STATUS_COLORS = {
    "Статус A — утверждён": "#2ca02c",
    "Статус B — к сдаче":   "#ffdd57",
    "Статус C — в работе":  "#ff7f0e",
    "Другие статусы":       "#9467bd",
    "Осталось по плану":    "#B0BEC5",
}

# Колонки сводной таблицы. Патч 17: «Дисциплина» и «Раздел» возвращены
# как обычные колонки (значение в каждой строке) — при этом остаются
# и заголовками групп.
OVERVIEW_COLUMNS = [
    "Дисциплина", "Раздел", "Шифр комплекта", "Наименование комплекта",
    "Общий статус", "Листов в Витро", "Листов (план)", "Срок готовности",
]

# Детальный план по листам комплекта — единственная детальная таблица
# (таблица А по комплектам удалена в патче 09: дублировала сводную).
# «Шифр листа» (патч 12): полный шифр = шифр комплекта + номер листа
# (например АТ-РД-СМИК-0-00 + 10 → АТ-РД-СМИК-0-00-10).
# Патч 23: таблица — ПОЛНОЕ объединение ведомости и Витро по паре
# «комплект + номер листа», поэтому добавлены «В ведомости» и
# «Статус листа в Витро».
SHEET_PLAN_COLUMNS = [
    "Дисциплина", "Раздел", "Комплект(ы)", "Номер листа", "Шифр листа",
    "Наименование листа", "Плановая дата", "Фактическая дата",
    "Статус выдачи", "В ведомости", "Статус листа в Витро",
]

# Значения колонки «Статус выдачи» (таблица Б).
STATUS_ISSUED = "Выдан"          # фактическая дата в Витро есть
STATUS_PLANNED = "Планируется"   # фактической даты нет

# Значения колонки «В ведомости» (таблица Б, патч 23).
IN_PLAN_YES = "Да"    # позиция есть в ведомости чертежей (plan_drawings)
IN_PLAN_NO = "Нет"    # лист есть только в Витро (добавлен из documents)
# Патч 24: у комплекта в ведомости только «шапки» (без номеров листов) —
# комплект в ведомости есть, но разбивки по листам нет.
IN_PLAN_KIT = "Да (комплект)"

# Служебные префиксы строк сводной таблицы (не комплекты — не сохраняются).
_GROUP_MARK = "📁"
_TOTAL_MARK = "ИТОГО"

MAX_DETAIL_ROWS = 2000  # строки детальных таблиц сверх лимита — в Excel


# ---------------------------------------------------------------------------
#  Данные Витро
# ---------------------------------------------------------------------------
@versioned_cache(600)
def _vitro_sheet_counts() -> dict[str, int]:
    """{шифр комплекта: количество УНИКАЛЬНЫХ листов в Витро}.

    Патч 14: дедупликация sheets.dedup_document_rows — единый
    стандарт всех вкладок (Сводка, Динамика, Экспорт, Управление):
      * ревизии/повторы листа с номером считаются ОДИН раз
        (ключ complex + sheet_number, последняя ревизия);
      * файлы с ПУСТЫМ sheet_number — самостоятельные листы
        (fallback по id);
      * complex НОРМАЛИЗУЕТСЯ (trim, регистр, латинские двойники):
        синк пишет complex как есть из папок SharePoint, поэтому
        один комплект мог храниться под несколькими написаниями —
        группировка делила его листы (пример СМИК: 33 вместо 44,
        фантомный дубль в «Только в Витро» раздувал бублик);
      * мусорные шифры (is_valid_kit_code) исключаются — как и раньше
        в _build_overview, теперь отсечение живёт в sheets.py.

    Патч 22.15: отсечение невалидных шифров из подсчёта УБРАНО —
    дедуп (без валидации) возвращает ВСЕ написания, в том числе с
    текстовым хвостом («АТ-РД-КСТ2-А-00  КОНТАКТНАЯ СЕТЬ …»): иначе
    такие строки отбрасывались ДО сопоставления с планом и комплект
    КСТ2 навсегда оставался «Планом (не загружен)». Мусор в таблицу
    и бублик по-прежнему не попадает: «Только в Витро» фильтрует
    is_valid_kit_code (патч 13), а листы зачитываются плану только
    через _vitro_claim_index — по правилам _kit_matches_complex.
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT id, complex, sheet_number, name, status, status_date
            FROM documents d
            WHERE complex IS NOT NULL
              AND """ + exclusions.sql_keep_doc("d") + """
        """).fetchall()
    counts: dict[str, int] = {}
    for r in dedup_document_rows([dict(x) for x in rows]):
        code = str(r.get("complex") or "").strip()
        if code:
            counts[code] = counts.get(code, 0) + 1
    return counts


def _is_pdf_document_leaf(leaf) -> bool:
    """Патч 22.17: документ — PDF?

    Признаки: имя файла с расширением «.pdf» (регистр не важен) либо
    реестровый PDF «Р-NNN» (патч 22.16 хранит его в documents БЕЗ
    расширения — leaf = «Р-381»). Прочие имена (например «.dwg» или
    пустые) PDF не считаются.
    """
    name = str(leaf or "").strip()
    if not name:
        return False
    if name.lower().endswith(".pdf"):
        return True
    return bool(_REGISTRY_PDF_LEAF_RE.match(name))


@versioned_cache(600)
def _vitro_pdf_complex_codes() -> frozenset[str]:
    """Патч 22.17: шифры комплексов, у которых есть хотя бы один
    PDF-документ в documents.

    Нужен для приоритета статуса ГИС-комплектов: есть PDF → комплект
    фактически загружен в Витро («Загружен в Витро»), нет PDF →
    «Передан (вне Витро)». Сопоставление с планом — НЕ здесь, а тем же
    хелпером патча 22.15 (_vitro_claim_index → _kit_matches_complex):
    комплекс с текстовым хвостом или ГИС-дробь зачитываются своему
    комплекту плана. Дедуп не нужен — важно само наличие PDF.
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT complex, leaf
            FROM documents d
            WHERE complex IS NOT NULL
              AND """ + exclusions.sql_keep_doc("d") + """
        """).fetchall()
    return frozenset(
        str(r["complex"]).strip()
        for r in rows
        if str(r["complex"] or "").strip()
        and _is_pdf_document_leaf(r["leaf"])
    )


@versioned_cache(600)
def _vitro_sheet_status_counts() -> dict[str, dict[str, int]]:
    """{шифр комплекта: {"A": n, "B": n, "C": n, "other": n}} —
    разбивка УНИКАЛЬНЫХ листов в Витро по статусам (патч 17).

    Патч 22.15: тот же дедуп БЕЗ отсечения невалидных шифров, что и
    в _vitro_sheet_counts (см. комментарий там): хвостовые комплексы
    («АТ-РД-КСТ2-А-00  КОНТАКТНАЯ СЕТЬ …») доходят до сопоставления
    с планом и попадают в бублик A/B/C через индекс зачёта. Статус
    нормализуется .strip().upper() — как в Сводке; «other» — все
    не-A/B/C (И, на согласовании, готовится к загрузке,
    аннулированные, прочие).
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT id, complex, sheet_number, name, status, status_date
            FROM documents d
            WHERE complex IS NOT NULL
              AND """ + exclusions.sql_keep_doc("d") + """
        """).fetchall()
    counts: dict[str, dict[str, int]] = {}
    for r in dedup_document_rows([dict(x) for x in rows]):
        code = str(r.get("complex") or "").strip()
        if not code:
            continue
        status_raw = str(r.get("status") or "").strip().upper()
        bucket = status_raw if status_raw in ("A", "B", "C") else "other"
        per = counts.setdefault(code, {"A": 0, "B": 0, "C": 0, "other": 0})
        per[bucket] += 1
    return counts


@versioned_cache(600)
def _vitro_kit_meta() -> dict[str, dict]:
    """{шифр: {name, discipline, section}} — справочник комплектов Витро.

    Приоритет источников для дисциплины/раздела:
      1. plan_kits (ведомость комплектов) — основной источник; для ГИС
         даёт 03_ЭС / КИТСО;
      2. complexes (Витро);
      3. documents — резервный источник. Патч 22.13: дисциплина ГИС
         теперь единая константа "ГИС" (parse_path), поэтому значение
         больше не отбрасывается.
    """
    meta: dict[str, dict] = {}
    with get_conn() as conn:
        for r in conn.execute(
            "SELECT code, name, discipline, section FROM plan_kits"
        ).fetchall():
            meta[r["code"]] = {
                "name": r["name"] or "",
                "discipline": r["discipline"] or "",
                "section": r["section"] or "",
            }
        for r in conn.execute(
            "SELECT code, name, discipline FROM complexes"
        ).fetchall():
            info = meta.setdefault(
                r["code"], {"name": "", "discipline": "", "section": ""})
            if not info["name"]:
                info["name"] = r["name"] or ""
            if not info["discipline"]:
                info["discipline"] = r["discipline"] or ""
        for r in conn.execute("""
            SELECT complex, discipline, section
            FROM documents WHERE complex IS NOT NULL
        """).fetchall():
            code = r["complex"]
            info = meta.setdefault(
                code, {"name": "", "discipline": "", "section": ""})
            disc = r["discipline"] or ""
            sect = r["section"] or ""
            if not info["discipline"] and disc:
                info["discipline"] = disc
            if not info["section"] and sect:
                info["section"] = sect
    return meta


@versioned_cache(600)
def _vitro_sheet_dates() -> dict[tuple[str, str], str]:
    """
    {(шифр комплекта, номер листа): дата статуса в Витро} — фактическая
    дата загрузки листа (MAX по ревизиям). Для колонки «Фактическая дата»
    таблицы Б.
    Патч 13: ключ шифра НОРМАЛИЗУЕТСЯ — план_drawings хранит уже
    нормализованные шифры, а documents.complex мог быть с пробелами/
    латиницей; без нормализации «Фактическая дата» не находилась и
    лист ошибочно считался «Планируется».
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT complex, sheet_number, MAX(status_date) AS d
            FROM documents d
            WHERE complex IS NOT NULL
              AND TRIM(COALESCE(sheet_number, '')) != ''
              AND status_date IS NOT NULL
              AND TRIM(COALESCE(status_date, '')) != ''
              AND """ + exclusions.sql_keep_doc("d") + """
            GROUP BY complex, sheet_number
        """).fetchall()
    return {
        (_norm_complex_code(r["complex"]),
         str(r["sheet_number"]).strip()): str(r["d"])
        for r in rows if r["d"]
    }


def _iso_to_date(v) -> date | None:
    """'YYYY-MM-DD[...]' / datetime.date → date; иначе None."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        if v is not None and pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------------------
#  Общая (сводная) таблица
# ---------------------------------------------------------------------------
def _is_gis_kit(code) -> bool:
    """Патч 22.11: комплект ГИС по префиксу «ГИС-РД-» — после нормализации
    шифра (регистр, пробелы, латинские двойники)."""
    return _norm_complex_code(code).startswith(GIS_KIT_PREFIX)


def _kit_matches_complex(kit_code, complex_code) -> bool:
    """Патч 22.15: сопоставление plan_kits.code ↔ documents.complex.

    Единое место сверки (рядом с _is_gis_kit). Раньше сравнение шло
    только на равенство после _norm_complex_code, из-за чего не
    зачитывались: (1) documents.complex с текстовым хвостом —
    «АТ-РД-КСТ2-А-00  КОНТАКТНАЯ СЕТЬ ТРОЛЛЕЙБУСА И ТРАМВАЯ ПО
    ВРЕМЕННОЙ СХЕМЕ»; (2) ГИС-план-коды с дробной частью —
    «ГИС-РД-СБ-АСЗП-0-00/10511.25.01-АСЗП» при комплексе в базе без
    неё. Правила — по убыванию строгости, первое сработавшее
    зачитывает:

      1. Точное совпадение после _norm_complex_code (как раньше):
         регистр, пробелы по краям, латинские двойники.
      2. (а) Комплекс = шифр плана + ПРОБЕЛ(Ы) + не-шифровый хвост.
         Условия все обязательны: шифр плана валиден
         (is_valid_kit_code); комплекс начинается с него; следующий
         символ — пробел; хвост после пробелов непуст и сам НЕ похож
         на РД-шифр (looks_like_rd_code) — иначе это другой комплект
         (или «две папки в одной»), а не наименование при шифре.
         Сравнение «шифр + пробел» вместо подстроки исключает ложные
         зачёты вида АТ-Р-КИ.ВК-2-00 ↔ АТ-РД-КИ.ВК-С-00.
      3. (б) Оба с префиксом «ГИС-РД-»: базовые части до «/» равны,
         дробная часть ровно с ОДНОЙ стороны, и та сторона — валидный
         дробный шифр комплекта (is_valid_kit_code), а не шифр листа
         («…/1.1» не проходит). Дроби с обеих сторон (даже равные
         попадают в правило 1) или разные — не зачитываются.
      4. (в) «Близнецы»: ОБА написания не проходят is_valid_kit_code
         (например, с запятой — «объединение двух комплектов», патч
         13) и после _norm_complex_code различаются только точками
         («АТ-РД-КЖ1,2-С-П2.3.ВР» / «АТ-РД-КЖ1,2-С-П2.3ВР») — один
         код. Для таблицы плана оба невалидны и в счёт не идут
         (патч 13); правило нужно диагностике: близнецы считаются
         ОДНОЙ позицией «вне плана», а не двумя.

    АТ-комплекты с дробью или хвостом, не подпадающие под условия,
    не зачитываются (strict by default).
    """
    nk = _norm_complex_code(kit_code)
    nc = _norm_complex_code(complex_code)
    if not nk or not nc:
        return False
    # 1. Точное/нормализованное совпадение
    if nk == nc:
        return True
    # 2. (а) комплекс = шифр плана + пробел(ы) + не-шифровый хвост
    if (is_valid_kit_code(nk)
            and nc.startswith(nk)
            and len(nc) > len(nk)
            and nc[len(nk)] == " "):
        tail = nc[len(nk):].lstrip(" ")
        if tail and not looks_like_rd_code(tail):
            return True
    # 3. (б) ГИС: база до «/» равна, дробь ровно с одной стороны
    if nk.startswith(GIS_KIT_PREFIX) and nc.startswith(GIS_KIT_PREFIX):
        kbase, kfrac, _ = nk.partition("/")
        cbase, cfrac, _ = nc.partition("/")
        if kbase and kbase == cbase:
            if kfrac and not cfrac and is_valid_kit_code(nk):
                return True
            if cfrac and not kfrac and is_valid_kit_code(nc):
                return True
    # 4. (в) близнецы: оба невалидны, различие только в точках
    if (not is_valid_kit_code(nk) and not is_valid_kit_code(nc)
            and nk.replace(".", "") == nc.replace(".", "")):
        return True
    return False


def _vitro_claim_index(vitro_codes, plan_codes) -> dict[str, str]:
    """Патч 22.15: индекс зачёта — какой комплект плана зачитывает
    каждый шифр Витро. Возвращает {шифр комплекса в Витро: шифр
    комплекта из plan_kits}.

    Сопоставление — единым хелпером _kit_matches_complex. Приоритет у
    более строгих правил: сначала ВСЕ точные/нормализованные
    совпадения, затем (а)/(б)/(в) — только для оставшихся без пары.
    Каждый шифр Витро зачитывается НЕ БОЛЕЕ чем одному комплекту
    плана — двойного счёта листов нет: если в плане есть и базовый
    ГИС-код, и его дробный вариант, листы базы уходят базовому
    (точное совпадение сильнее правила (б)).
    """
    plan_list = sorted({str(c or "").strip()
                        for c in (plan_codes or []) if c})
    norm_to_plan: dict[str, str] = {}
    for p in plan_list:
        np_ = _norm_complex_code(p)
        if np_ and np_ not in norm_to_plan:
            norm_to_plan[np_] = p
    claims: dict[str, str] = {}
    rest: list[str] = []
    for cx in (vitro_codes or []):
        ncx = _norm_complex_code(cx)
        if not ncx:
            continue
        p = norm_to_plan.get(ncx)
        if p:
            claims[str(cx)] = p
        else:
            rest.append(str(cx))
    claimed_norms = {_norm_complex_code(cx) for cx in claims}
    rest_plan = [p for p in plan_list
                 if _norm_complex_code(p) not in claimed_norms]
    for cx in rest:
        for p in rest_plan:
            if _kit_matches_complex(p, cx):
                claims[cx] = p
                break
    return claims


def _build_overview(include_vitro_only: bool) -> pd.DataFrame:
    """
    Одна строка = один комплект: план (ведомости) + Витро.
    Общий статус вычисляется: Загружен в Витро / Загружается (частично) /
    План (не загружен) / Только в Витро.

    Патч 13: комплекты с шифрами, не проходящими is_valid_kit_code
    (мусор с запятыми/точками вида «АТ-РД-КЖ1,2-С-П2.3.ВР» и прочие
    не-шифры), НЕ попадают в таблицу и бублик, даже если пришли
    из Витро (статус «Только в Витро») или лежат в plan_kits с
    старых загрузок. Без фильтра «Комплектов всего» оставалось 541
    вместо реальных 421.

    Патч 22.15: сверка plan_kits.code ↔ documents.complex — не только
    равенство после _norm_complex_code, а единый индекс зачёта
    (_vitro_claim_index → _kit_matches_complex): зачитываются комплексы
    с текстовым хвостом («АТ-РД-КСТ2-А-00  КОНТАКТНАЯ СЕТЬ …») и
    ГИС-план-коды с дробью против базовых комплексов; без двойного
    счёта. Мусорный шифр не зачитывается (валидация — как в патче 13).

    Патч 22.17: приоритет статуса ГИС-комплектов. Если у комплекта есть
    хотя бы один PDF-документ в documents (_vitro_pdf_complex_codes,
    зачёт плану — тем же индексом 22.15), статус «Загружен в Витро»;
    «Передан (вне Витро)» — только для ГИС без документов в базе.
    """
    plan = load_plan_kits()
    drawings = load_plan_drawings()
    vitro_counts = _vitro_sheet_counts()
    plan_qty = {}
    if not drawings.empty:
        # Патч 22.6: SQLite не проверяет типы INTEGER-колонок, поэтому в
        # plan_drawings.qty может оказаться ТЕКСТ. Тогда весь столбец после
        # read_sql — object, и groupby(...).sum() склеивает строки
        # (TypeError: can only concatenate str (not "int") to str /
        # ValueError: invalid literal for int()). Приводим к числам:
        # нечисловой текст → NaN, как и NULL → плановых листов 0.
        # Число текстом («3») остаётся числом 3 (errors="coerce" его парсит).
        qty_num = pd.to_numeric(drawings["qty"], errors="coerce")
        # Бесконечность тоже недостижима в плане, но int(inf) роняет
        # сводку (OverflowError) — трактуем как отсутствие количества.
        qty_num = qty_num.mask(
            qty_num.isin([float("inf"), float("-inf")]))
        plan_qty = (
            drawings.assign(qty=qty_num)
            .groupby("kit_code")["qty"]
            .sum()
            .fillna(0)
            .to_dict()
        )

    # Патч 22.15: сопоставление plan_kits.code ↔ documents.complex —
    # единый индекс зачёта (хелпер _kit_matches_complex): точное/
    # нормализованное совпадение, затем «шифр + пробел + хвост» (КСТ2),
    # ГИС-дробь, близнецы. Листы комплекса уходят ОДНОМУ комплекту
    # плана — двойного счёта нет. Валидация план-кодов — та же, что
    # в цикле ниже (мусор патча 13 зачёту не подлежит).
    plan_codes_valid = [
        r["code"] for _, r in plan.iterrows() if is_valid_kit_code(r["code"])
    ] if not plan.empty else []
    claims = _vitro_claim_index(vitro_counts.keys(), plan_codes_valid)
    sheets_for_plan: dict[str, int] = {}
    for cx, pc in claims.items():
        sheets_for_plan[pc] = (
            sheets_for_plan.get(pc, 0) + int(vitro_counts.get(cx, 0)))

    # Патч 22.17: какие комплекты плана имеют хотя бы один PDF-документ
    # в базе. Зачёт — тем же хелпером 22.15, что и листы (сортировка —
    # для детерминированности обхода). Используется только для
    # приоритета статуса ГИС-комплектов.
    pdf_claims = _vitro_claim_index(
        sorted(_vitro_pdf_complex_codes()), plan_codes_valid)
    plan_with_pdf = set(pdf_claims.values())

    rows = []
    if not plan.empty:
        for _, r in plan.iterrows():
            code = r["code"]
            if not is_valid_kit_code(code):
                continue  # исторический мусор в plan_kits (патч 13)
            # Патч 22.15: листы и признак «в Витро» — по индексу зачёта
            # (хвостовые комплексы и ГИС-дробь зачитываются плану)
            sheets_vitro = int(sheets_for_plan.get(code, 0))
            in_vitro = sheets_vitro > 0
            sheets_plan = int(plan_qty.get(code, 0))
            if _is_gis_kit(code):
                # Патч 22.11 + 22.17: ГИС-комплект с PDF-документом в
                # базе фактически загружен — приоритет «Загружен в
                # Витро». «Передан (вне Витро)» — только без документов.
                status = ("Загружен в Витро" if code in plan_with_pdf
                          else KIT_STATUS_PASSED)
            elif in_vitro and sheets_plan > 0 and sheets_vitro < sheets_plan:
                status = "Загружается (частично)"
            elif in_vitro:
                status = "Загружен в Витро"
            else:
                status = "План (не загружен)"
            rows.append({
                "code": code,
                "name": r["name"] or "",
                "discipline": r["discipline"] or "",
                "section": r["section"] or "",
                "plan_status": r["plan_status"] or "",
                "due_date": r["due_date"] or None,
                "sheets_vitro": sheets_vitro,
                "sheets_plan": sheets_plan,
                "status": status,
                # «Передан» засчитывается выполненным (как «в Витро»)
                "in_vitro": in_vitro or status == KIT_STATUS_PASSED,
                "updated_at": r["updated_at"] or "",
                "updated_by": r["updated_by"] or "",
            })

    if include_vitro_only:
        meta = _vitro_kit_meta()
        claimed = set(claims)
        for code in sorted(vitro_counts):
            if code in claimed:
                continue  # зачтено комплекту плана (патч 22.15)
            if not is_valid_kit_code(code):
                continue  # мусорный шифр из папок Витро (патч 13)
            info = meta.get(code, {})
            rows.append({
                "code": code,
                "name": info.get("name", ""),
                "discipline": info.get("discipline", ""),
                "section": info.get("section", ""),
                "plan_status": "",
                "due_date": None,
                "sheets_vitro": vitro_counts[code],
                "sheets_plan": 0,
                "status": "Только в Витро",
                "in_vitro": True,
                "updated_at": "",
                "updated_by": "",
            })

    if not rows:
        return pd.DataFrame(columns=["code"])

    df = pd.DataFrame(rows).sort_values("code").reset_index(drop=True)
    return df


def _overview_to_grouped_display(df: pd.DataFrame
                                 ) -> tuple[pd.DataFrame, set]:
    """
    Внутренний DataFrame → сводная таблица с группировкой
    «Дисциплина → Раздел» (как в Сводке по проекту):

        📁 01_АР · Подземная часть        (заголовок группы + суммы)
        АТ-РД-АР1-С-00   Архитектура …    (комплекты группы)
        …
        ИТОГО                             (суммы по всему отбору)

    Колонки — OVERVIEW_COLUMNS (с патча 17 включают «Дисциплину» и
    «Раздел»: они и заголовки групп, и значения в строках).
    Срок готовности — тип date (для DateColumn).

    Возвращает (display_df, valid_codes) — valid_codes нужен
    _save_due_dates, чтобы служебные строки (📁… / ИТОГО) не попадали
    в UPDATE.
    """
    if df.empty:
        return pd.DataFrame(columns=OVERVIEW_COLUMNS), set()

    def _sort_key(val: str) -> tuple[int, str]:
        v = str(val or "")
        return (1, "") if v == "" else (0, v)

    groups: list[tuple[str, str, pd.DataFrame]] = []
    for (disc, sect), sub in df.groupby(
            ["discipline", "section"], dropna=False, sort=True):
        groups.append((str(disc or ""), str(sect or ""), sub))
    groups.sort(key=lambda g: (_sort_key(g[0]), _sort_key(g[1])))

    out_rows = []
    valid_codes: set = set()
    sum_vitro = sum_plan = 0

    for disc, sect, sub in groups:
        disc_label = disc if disc else "— без дисциплины"
        sect_label = sect if sect else "— без раздела"
        out_rows.append({
            "Шифр комплекта":
                f"{_GROUP_MARK} {disc_label} · {sect_label}",
            "Наименование комплекта": f"комплектов: {len(sub)}",
            "Дисциплина": disc_label,
            "Раздел": sect_label,
            "Общий статус": "",
            "Листов в Витро": int(sub["sheets_vitro"].astype(int).sum()),
            "Листов (план)": int(sub["sheets_plan"].astype(int).sum()),
            "Срок готовности": None,
        })
        for _, r in sub.iterrows():
            valid_codes.add(r["code"])
            sum_vitro += int(r["sheets_vitro"])
            sum_plan += int(r["sheets_plan"])
            out_rows.append({
                "Шифр комплекта": r["code"],
                "Наименование комплекта": r["name"] or "",
                "Дисциплина": str(r["discipline"] or ""),
                "Раздел": str(r["section"] or ""),
                "Общий статус": r["status"] or "",
                "Листов в Витро": int(r["sheets_vitro"]),
                "Листов (план)": int(r["sheets_plan"]),
                "Срок готовности": _iso_to_date(r["due_date"]),
            })

    out_rows.append({
        "Шифр комплекта": _TOTAL_MARK,
        "Наименование комплекта": f"всего комплектов: {len(valid_codes)}",
        "Дисциплина": "",
        "Раздел": "",
        "Общий статус": "",
        "Листов в Витро": sum_vitro,
        "Листов (план)": sum_plan,
        "Срок готовности": None,
    })

    return pd.DataFrame(out_rows, columns=OVERVIEW_COLUMNS), valid_codes


def _norm_editor_date(v):
    """Нормализация даты из data_editor для сравнения:
    None / NaT / NaN → None, datetime → date."""
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, datetime):
        return v.date()
    return v


def _current_user() -> str:
    """Имя текущего пользователя (отдельная функция — для тестов)."""
    return st.session_state.get("user", "")


def _save_due_dates(display_before: pd.DataFrame,
                    display_after: pd.DataFrame,
                    valid_codes: set) -> int:
    """Разница сроков готовности → UPDATE в БД. Строки-заголовки групп
    (📁…) и «ИТОГО» игнорируются. None/NaT считаются одинаковыми —
    иначе незатронутые пустые ячейки дают ложные отличия и вкладка
    зацикливается на сохранении (см. патч 07). Возвращает число строк
    (или -1, если требуется имя пользователя)."""
    changes: dict[str, str] = {}
    for i in range(len(display_after)):
        code = display_after.iloc[i]["Шифр комплекта"]
        if code not in valid_codes:
            continue  # служебная строка (группа / ИТОГО) — не комплект
        old = _norm_editor_date(display_before.iloc[i]["Срок готовности"])
        new = _norm_editor_date(display_after.iloc[i]["Срок готовности"])
        if old != new:
            changes[code] = None if new is None else new.isoformat()
    if not changes:
        return 0
    user = _current_user()
    if not user or user == "инженер":
        return -1  # требуется имя пользователя
    return update_plan_due_dates(changes, user)


# ---------------------------------------------------------------------------
#  Экспорт сводного плана в Excel
# ---------------------------------------------------------------------------
_HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
_TOTAL_FILL = PatternFill("solid", fgColor="D9D9D9")
_TOTAL_FONT = Font(bold=True, size=11)
_THIN = Side(style="thin", color="B0B0B0")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_WRAP = Alignment(wrap_text=True, vertical="top")


@st.cache_data(show_spinner=False)
def _export_overview_excel(df: pd.DataFrame) -> bytes:
    """Сводный план готовности → Excel с форматированием."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Сводный план"

    headers = list(df.columns)
    n_cols = len(headers)

    # Заголовки
    for j, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=j, value=h)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.border = _BORDER
        cell.alignment = Alignment(wrap_text=True, vertical="center")

    # Данные
    for i, row in enumerate(df.itertuples(index=False), start=2):
        for j, v in enumerate(row, start=1):
            cell = ws.cell(row=i, column=j, value=v)
            cell.border = _BORDER
            cell.alignment = _WRAP
            # Подсветка служебных строк (группы и ИТОГО)
            first_val = str(v).strip()
            if first_val.startswith(_GROUP_MARK) or first_val == _TOTAL_MARK:
                cell.font = _TOTAL_FONT
                cell.fill = _TOTAL_FILL

    # Ширина колонок: под содержимое (макс 60)
    for j, h in enumerate(headers, start=1):
        col_letter = get_column_letter(j)
        max_w = max(
            len(str(h)) + 2,
            max(
                (len(str(ws.cell(row=i, column=j).value or ""))
                 for i in range(2, ws.max_row + 1)),
                default=10,
            ),
        )
        ws.column_dimensions[col_letter].width = min(max_w, 60)

    # Заморозка заголовка и автофильтр
    ws.freeze_panes = "A2"
    if ws.max_row >= 2:
        ws.auto_filter.ref = f"A1:{get_column_letter(n_cols)}{ws.max_row}"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _render_overview_table(overview_filtered: pd.DataFrame,
                           date_from=None, date_to=None) -> None:
    """Секция 4. «Сводный план готовности комплектов и количества
    выданных листов»: группировка по «Дисциплина → Раздел», строка
    «ИТОГО», редактируемый срок. Период «с/по» фильтрует комплекты
    по «Сроку готовности» (патчи 09–10)."""
    st.markdown(
        "##### 📋 Сводный план готовности комплектов "
        "и количества выданных листов")

    overview_period = _apply_period_to_overview(
        overview_filtered, date_from, date_to)

    if overview_period.empty:
        if overview_filtered.empty:
            st.info(
                "Нет комплектов по выбранным фильтрам. Разверните блок "
                "«📥 Вводные данные» и загрузите ведомости Excel."
            )
        else:
            st.info(
                "Нет комплектов со сроком готовности в выбранном периоде "
                f"({_period_label(date_from, date_to)}). Комплекты без "
                "срока при активном периоде скрываются."
            )
        return

    display_before, valid_codes = _overview_to_grouped_display(
        overview_period)

    # Сводный план: это РЕДАКТОР срока («Срок готовности» — единственная
    # редактируемая колонка). Данные получает общая функция зебры
    # (`groups.zebra_editor` → `zebra_only`, цвета только в groups.py).
    # Streamlit 1.64 применяет стили pandas.Styler в st.data_editor только
    # к НЕредактируемым колонкам (см. докстринг st.data_editor), поэтому
    # на колонке срока полоски обрываются — это осознанное ограничение.
    # Откат — одна строка: `ZEBRA_IN_EDITORS = False` в vitro/groups.py.
    # Колонки и возврат правок те же: edited — обычный DataFrame.
    edited = st.data_editor(
        groups.zebra_editor(display_before),
        width='stretch',
        hide_index=True,
        num_rows="fixed",
        height=min(max(len(display_before) * 42 + 40, 300), 700),
        column_config={
            "Шифр комплекта": st.column_config.TextColumn(width=240),
            "Наименование комплекта": st.column_config.TextColumn(
                width=420),
            "Дисциплина": st.column_config.TextColumn(width=110),
            "Раздел": st.column_config.TextColumn(width=100),
            "Общий статус": st.column_config.TextColumn(width=170),
            "Листов в Витро": st.column_config.NumberColumn(width=110),
            "Листов (план)": st.column_config.NumberColumn(width=110),
            "Срок готовности": st.column_config.DateColumn(
                "Срок готовности",
                format="DD.MM.YYYY",
                width=140,
                help="Редактируется в строках комплектов — изменения "
                     "сохраняются автоматически.",
            ),
        },
        disabled=[
            "Шифр комплекта", "Наименование комплекта",
            "Дисциплина", "Раздел", "Общий статус",
            "Листов в Витро", "Листов (план)",
        ],
        key="plan_overview_editor",
    )

    n = _save_due_dates(display_before, edited, valid_codes)
    if n > 0:
        # БЕЗ st.rerun(): повторный реран сразу после сохранения вызывал
        # зацикливание вкладки (см. патч 07). Значения уже отображаются
        # в редакторе, БД обновлена — остальное подтянется при следующем
        # естественном реране.
        st.toast(f"Срок готовности обновлён: {n} компл.")
    elif n == -1:
        st.warning(
            "✏️ Изменены сроки готовности. Введите имя, чтобы сохранить: "
            "нажмите кнопку ниже."
        )
        if st.button("💾 Сохранить сроки готовности", type="primary",
                     key="plan_save_due_btn"):
            user = ensure_user()
            if user:
                changed = _save_due_dates(display_before, edited, valid_codes)
                if changed > 0:
                    st.toast(f"Срок готовности сохранён: {changed} компл.")
                st.rerun()

    st.caption(
        f"Комплектов: **{len(overview_period)}** · "
        f"листов в Витро: **{int(overview_period['sheets_vitro'].sum())}** · "
        f"листов (план): **{int(overview_period['sheets_plan'].sum())}**. "
        "Группировка: Дисциплина → Раздел (строки «📁…» — заголовки групп, "
        "«ИТОГО» — суммы по отбору). Срок готовности редактируется "
        "в строках комплектов."
    )
    if date_from or date_to:
        st.caption(
            f"Учтён период: **{_period_label(date_from, date_to)}** "
            "(по «Сроку готовности»)."
        )

    # ---- Кнопка выгрузки в Excel ----
    excel_bytes = _export_overview_excel(display_before)
    st.download_button(
        "📥 Выгрузить в Excel: Сводный план",
        data=excel_bytes,
        file_name=export_filename("Сводный план"),
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        width='content',
        key="plan_overview_export",
        help="Выгрузка сводного плана готовности в Excel с форматированием.",
    )


# ---------------------------------------------------------------------------
#  Фильтры (единый стандарт + статус комплекта)
# ---------------------------------------------------------------------------
def _plan_kit_options_fn(disc, sect, block_codes) -> dict[str, str]:
    """
    Комплекты для каскада: справочник Витро + комплекты из плана
    (их ещё нет в Витро, но они есть в ведомостях).
    """
    base = _load_kit_options(disc, sect, block_codes)
    plan = load_plan_kits()
    if plan.empty:
        return base
    for _, r in plan.iterrows():
        code = r["code"]
        if disc and (r["discipline"] or "") not in disc:
            continue
        if sect and (r["section"] or "") not in sect:
            continue
        if block_codes and _extract_4th_block(code) not in block_codes:
            continue
        if code not in base:
            base[code] = f"{code} — {r['name']}" if r["name"] else code
    return dict(sorted(base.items()))


def _render_filters() -> dict:
    """
    Единый стандарт фильтров (как в Сводке) + фильтр «Статус комплекта»
    и «Только с датами» в 3-м ряду.
    """
    def _plan_extra_row():
        c1, c2 = st.columns(2)
        with c1:
            kit_status = st.multiselect(
                "Статус комплекта",
                options=KIT_STATUS_OPTIONS,
                placeholder="Все",
                key="plan_kit_status",
                help="«План (не загружен)» — комплект ещё не загружен "
                     "в Витро. «Только в Витро» — нет в ведомостях.",
            )
        with c2:
            only_dated = st.checkbox(
                "Только позиции со сроками",
                value=False,
                key="plan_only_dated",
                help="Скрыть позиции без срока готовности и без плановой даты.",
            )
        return {
            "kit_status": tuple(kit_status),
            "only_dated": bool(only_dated),
        }

    return render_standard_filters(
        key_prefix="plan_",
        expander_label="Фильтры",
        expanded=True,
        show_remark_status=False,
        show_sheet_status=False,
        kit_options_fn=_plan_kit_options_fn,
        extra_row=_plan_extra_row,
    )


def _render_period_block() -> tuple[date | None, date | None]:
    """
    Секция 2. Период «с / по» — сразу под блоком фильтров, до общей
    таблицы. Применяется к сводной таблице (по «Сроку готовности»)
    и к детальному плану по листам (по «Плановой дате»).
    """
    c1, c2, c3 = st.columns([1, 1, 2])
    with c1:
        date_from = st.date_input(
            "Период: с",
            value=None,
            min_value=date(2020, 1, 1),
            max_value=date(2100, 12, 31),
            key="plan_date_from",
            help="Период применяется к сводной таблице и к плану по "
                 "листам: у комплекта — срок готовности, у листа — "
                 "плановая дата (или срок комплекта, если у листа даты "
                 "нет). Бублики от периода не зависят.",
        )
    with c2:
        date_to = st.date_input(
            "по",
            value=None,
            min_value=date(2020, 1, 1),
            max_value=date(2100, 12, 31),
            key="plan_date_to",
        )
    with c3:
        st.caption(
            "Применяется к сводной таблице (по «Сроку готовности» "
            "комплекта) и к плану по листам (по «Плановой дате» листа). "
            "Пустые даты при активном периоде скрываются. Бублики "
            "от периода не зависят."
        )
    return date_from, date_to


def _apply_overview_filters(overview: pd.DataFrame, flt: dict) -> pd.DataFrame:
    """Стандартные фильтры + статус комплекта → к общей таблице."""
    if overview.empty:
        return overview
    out = overview
    if flt["disc"]:
        out = out[out["discipline"].isin(flt["disc"])]
    if flt["section"]:
        out = out[out["section"].isin(flt["section"])]
    if flt["kits"]:
        out = out[out["code"].isin(flt["kits"])]
    if flt["block_codes"]:
        blocks = out["code"].apply(_extract_4th_block)
        out = out[blocks.isin(flt["block_codes"])]
    if flt["marka"]:
        m = flt["marka"].strip().upper()
        if m:
            out = out[out["code"].apply(_extract_2nd_block) == m]
    kit_status = flt["extra"].get("kit_status", ())
    if kit_status:
        out = out[out["status"].isin(kit_status)]
    return out


def _apply_period_to_overview(df: pd.DataFrame,
                              date_from, date_to) -> pd.DataFrame:
    """Период «с/по» → фильтр сводной таблицы по «Сроку готовности».

    При активном периоде остаются только комплекты, чей срок попадает
    в диапазон (границы включительно); комплекты без срока скрываются —
    иначе «ИТОГО» считал бы позиции вне периода (патч 09).
    """
    if df.empty or not (date_from or date_to):
        return df
    out = df[df["due_date"].notna()]
    if out.empty:
        return out
    iso = out["due_date"].astype(str).str.slice(0, 10)
    if date_from:
        out = out[iso >= date_from.isoformat()]
    if date_to:
        out = out[iso <= date_to.isoformat()]
    return out


def _plan_totals(overview_filtered: pd.DataFrame) -> dict:
    """Сводные числа для бубликов — по всему отфильтрованному отбору
    (без учёта периода).

    Листов всего = max(сумма листов по плану, сумма листов в Витро):
    листы комплектов, которых нет в ведомостях чертежей («Только в
    Витро»), и листы сверх плана (повторы, извещения) не теряются —
    иначе бублик показывал меньше, чем Сводка по проекту (патч 09:
    было 9 142 вместо 12 880).

    Возвращает словарь:
      kits_total / kits_loaded / kits_plan — комплектов всего, в Витро,
                                             план к загрузке;
      sheets_total / sheets_vitro / sheets_plan — листов всего (max),
                                             в Витро, по плану;
      sheets_excess — листов сверх плана (Витро − план, ≥ 0);
      sheets_remaining — осталось по плану (план − Витро, ≥ 0);
      sheets_done — выдано (total − remaining; при преимуществе плана
                    совпадает с «в Витро»)."""
    if overview_filtered.empty:
        return {k: 0 for k in (
            "kits_total", "kits_loaded", "kits_passed", "kits_plan",
            "sheets_total", "sheets_vitro", "sheets_plan", "sheets_excess",
            "sheets_remaining", "sheets_done")}
    n_total = len(overview_filtered)
    # Патч 22.11: три категории комплектов — «Загружено в Витро»
    # (статус), «Передан (вне Витро)» (ГИС без документов),
    # «План к загрузке» (остаток). Патч 22.17: ГИС с PDF-документами
    # учитывается в «Загружено» (in_vitro), а не в «Передан».
    n_passed = int((overview_filtered["status"] == KIT_STATUS_PASSED).sum())
    n_loaded = int(overview_filtered["in_vitro"].astype(bool).sum()) - n_passed
    sheets_vitro = int(overview_filtered["sheets_vitro"].astype(int).sum())
    sheets_plan = int(overview_filtered["sheets_plan"].astype(int).sum())
    sheets_total = max(sheets_vitro, sheets_plan)
    sheets_excess = max(0, sheets_vitro - sheets_plan)
    sheets_remaining = max(0, sheets_plan - sheets_vitro)
    return {
        "kits_total": n_total,
        "kits_loaded": n_loaded,
        "kits_passed": n_passed,
        "kits_plan": n_total - n_loaded - n_passed,
        "sheets_total": sheets_total,
        "sheets_vitro": sheets_vitro,
        "sheets_plan": sheets_plan,
        "sheets_excess": sheets_excess,
        "sheets_remaining": sheets_remaining,
        "sheets_done": sheets_total - sheets_remaining,
    }


# ---------------------------------------------------------------------------
#  Бублики
# ---------------------------------------------------------------------------
def _donut(fig_data: pd.DataFrame, names_col: str, values_col: str,
           key: str, center_total: str,
           color_map: dict | None = None) -> None:
    """Бублик в стиле Сводки: без легенды, проценты внутри.

    Патч 17: легенда убрана — подписи сегментов даёт список
    справа от бублика; цветовая карта задаётся параметром
    color_map (по умолчанию — статусы комплектов).
    """
    if fig_data.empty or int(fig_data[values_col].sum()) == 0:
        st.caption("Нет данных для диаграммы.")
        return
    fig = px.pie(
        fig_data,
        names=names_col,
        values=values_col,
        hole=0.45,
        color=names_col,
        color_discrete_map=color_map or KIT_STATUS_COLORS,
    )
    fig.update_traces(
        textposition="inside",
        textinfo="percent",
        textfont_size=11,
    )
    fig.update_layout(
        showlegend=False,
        margin=dict(l=5, r=5, t=5, b=5),
        height=200,
        annotations=[dict(
            text=center_total,
            showarrow=False,
            font=dict(size=16, color="#1F4E78"),
            x=0.5, y=0.5,
        )],
    )
    st.plotly_chart(fig, width='stretch', key=key)


def _fmt_num(n) -> str:
    """Число с пробелами-разделителями тысяч: 12 880."""
    try:
        return f"{int(n):,}".replace(",", " ")
    except (TypeError, ValueError):
        return str(n)


def _render_donuts(overview_filtered: pd.DataFrame) -> tuple[int, int]:
    """Секция 3. Бублики «Комплектов всего/план» и «Листов всего/план»
    — сразу после фильтров и периода, до таблиц (патч 10).

    Патч 17: стиль Сводки — слева бублик без легенды, справа список
    с маркерами и числами. Загруженные листы разбиты по статусам
    A/B/C/Другие (_vitro_sheet_status_counts — тот же дедуп
    документов, что и у «Листов в Витро»; с патча 22.15 — зачёт
    через единый индекс _vitro_claim_index, поэтому
    A + B + C + Другие = «Листов в Витро» по отбору). Числа — из
    _plan_totals: по всему отфильтрованному отбору (без периода),
    включая комплекты «Только в Витро». «Листов всего» = max(план,
    УНИКАЛЬНЫХ листов в Витро) — см. патчи 09–10.

    Патч 18 (В3): «Другие статусы» — фиолетовый #9467bd (🟣),
    «Осталось по плану» — серый #B0BEC5 (⚪). «Сверх плана» не
    категория бублика и не метрика списка: это часть A/B/C/Других,
    выводится только справочной плашкой ℹ️ под бубликом.
    """
    st.markdown("##### 🎯 Комплектов и листов: всего / план")

    totals = _plan_totals(overview_filtered)
    if totals["kits_total"] == 0:
        st.info("Нет комплектов по выбранным фильтрам.")
        return (0, 0)

    # ---- КОМПЛЕКТЫ: все отфильтрованные, включая «Только в Витро» ----
    n_total = totals["kits_total"]
    n_loaded = totals["kits_loaded"]
    n_passed = totals["kits_passed"]
    n_plan = totals["kits_plan"]

    kits_data = pd.DataFrame([
        {"Группа": "Загружено в Витро", "Количество": n_loaded},
        {"Группа": KIT_STATUS_PASSED, "Количество": n_passed},
        {"Группа": "План к загрузке", "Количество": n_plan},
    ])
    kits_data = kits_data[kits_data["Количество"] > 0]

    st.markdown("###### Комплекты")
    k_left, k_right = st.columns([2, 3])
    with k_left:
        st.caption(f"Комплектов всего: **{n_total}**")
        _donut(kits_data, "Группа", "Количество", "plan_pie_kits",
               center_total=f"{n_total}",
               color_map={
                   "Загружено в Витро": KIT_STATUS_COLORS["Загружен в Витро"],
                   KIT_STATUS_PASSED: KIT_STATUS_COLORS[KIT_STATUS_PASSED],
                   "План к загрузке": KIT_STATUS_COLORS["План (не загружен)"],
               })
    with k_right:
        st.metric(
            "🟢 Загружено в Витро", _fmt_num(n_loaded),
            help="Комплекты, у которых есть хотя бы один лист в Витро "
                 "(включая «Только в Витро» — отсутствующие в "
                 "ведомостях). С патча 22.17 сюда же входят "
                 "ГИС-комплекты с PDF-документами в базе.",
        )
        st.metric(
            "🔵 Передан (вне Витро)", _fmt_num(n_passed),
            help="ГИС-комплекты (префикс ГИС-РД-) БЕЗ PDF-документов в "
                 "базе: переданы вне Витро, засчитываются выполненными. "
                 "ГИС-комплекты с документами считаются загруженными "
                 "(патч 22.17).",
        )
        st.metric(
            "🟣 План к загрузке", _fmt_num(n_plan),
            help="Комплекты из ведомостей, которых ещё нет в Витро "
                 "и которые не переданы.",
        )
        st.caption(
            f"Арифметика: {_fmt_num(n_loaded)} + {_fmt_num(n_passed)} + "
            f"{_fmt_num(n_plan)} = **{_fmt_num(n_total)}**."
        )

    # ---- ЛИСТЫ: разбивка загруженных по статусам A/B/C/Другие ----
    # «всего» = max(план ведомостей, фактически в Витро): листы
    # комплектов без ведомостей и превышения плана (повторы,
    # извещения) не теряются — при преимуществе Витро показываем
    # «сверх плана», при преимуществе плана — «осталось по плану».
    n_a = n_b = n_c = n_other = 0
    if not overview_filtered.empty:
        status_counts = _vitro_sheet_status_counts()
        # Патч 22.15: те же правила зачёта, что и в таблице — единый
        # индекс (комплекс с текстовым хвостом уходит своему комплекту
        # плана; двойного счёта у пар «базовый ГИС-код + дробный» нет),
        # поэтому A + B + C + Другие по-прежнему сходится с колонкой
        # «Листов в Витро».
        claims = _vitro_claim_index(
            status_counts.keys(), set(overview_filtered["code"]))
        for cx in claims:
            per = status_counts.get(cx)
            if per:
                n_a += per["A"]
                n_b += per["B"]
                n_c += per["C"]
                n_other += per["other"]

    sheets_total = totals["sheets_total"]
    sheets_vitro = totals["sheets_vitro"]
    sheets_plan = totals["sheets_plan"]
    sheets_remaining = totals["sheets_remaining"]
    sheets_excess = totals["sheets_excess"]

    sheets_data = pd.DataFrame([
        {"Группа": "Статус A — утверждён", "Количество": n_a},
        {"Группа": "Статус B — к сдаче",   "Количество": n_b},
        {"Группа": "Статус C — в работе",  "Количество": n_c},
        {"Группа": "Другие статусы",       "Количество": n_other},
        {"Группа": "Осталось по плану",    "Количество": sheets_remaining},
    ])
    sheets_data = sheets_data[sheets_data["Количество"] > 0]

    st.markdown("###### Листы")
    s_left, s_right = st.columns([2, 3])
    with s_left:
        cap = (f"Листов всего: **{sheets_total}** · "
               f"в Витро: **{sheets_vitro}** · "
               f"в плане: **{sheets_plan}**")
        if sheets_excess:
            cap += f" · сверх плана: **{sheets_excess}**"
        st.caption(cap)
        _donut(sheets_data, "Группа", "Количество", "plan_pie_sheets",
               center_total=f"{sheets_total}",
               color_map=SHEET_STATUS_COLORS)
    with s_right:
        st.metric(
            "🟢 Статус A — утверждён", _fmt_num(n_a),
            help="Уникальные листы в Витро со статусом A "
                 "(последняя ревизия, дедуп как в Сводке).",
        )
        st.metric(
            "🟡 Статус B — к сдаче", _fmt_num(n_b),
            help="Уникальные листы в Витро со статусом B.",
        )
        st.metric(
            "🟠 Статус C — в работе", _fmt_num(n_c),
            help="Уникальные листы в Витро со статусом C.",
        )
        st.metric(
            "🟣 Другие статусы", _fmt_num(n_other),
            help="Статус И, «на согласовании Заказчика», «готовится "
                 "к загрузке», аннулированные и прочие листы в Витро.",
        )
        if sheets_remaining > 0:
            st.metric(
                "⚪ Осталось по плану", _fmt_num(sheets_remaining),
                help="План ведомостей минус листы в Витро.",
            )

    if sheets_excess:
        st.caption(
            f"ℹ️ В Витро на **{sheets_excess}** лист(ов) больше планового "
            "количества (комплекты без ведомостей чертежей, повторы, "
            "извещения, приложения) — они включены в «Листов всего», "
            "чтобы сумма совпадала с Сводкой по проекту."
        )
    return (n_total, sheets_total)


# ---------------------------------------------------------------------------
#  Таблица Б. Детальный план по листам комплекта
# ---------------------------------------------------------------------------
def _norm_sheet_no(value) -> str:
    """Номер листа для склейки «план ↔ Витро»: trim, верхний регистр,
    латинские двойники → кириллица («Зд-1-01» ↔ «ЗД-1-01»). Пустой
    номер остаётся пустой строкой — такие строки не склеиваются."""
    return _norm_complex_code(value)


@versioned_cache(600)
def _vitro_sheet_rows() -> list[dict]:
    """Уникальные листы Витро (documents) для детального плана (патч 23).

    Один запрос на всю вкладку: строки дедуплицируются штатным
    sheets.dedup_document_rows — тем же кодом, что Сводка и бублики
    (последняя ревизия листа, «липкое» аннулирование, нормализация
    complex). Фильтр «Исключённые листы» применяется внутри
    дедупликации (exclusions.filter_document_rows), а его подпись
    входит в ключ versioned_cache — после переключения фильтра кэш
    пересчитывается.

    Пустой sheet_number (файлы, приложения) НЕ отсекается: такие
    документы показываются в детальном плане отдельными строками —
    склейка с ведомостью по паре «комплект + номер» для них
    невозможна.
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT complex, sheet_number, name, status, status_date
            FROM documents
            WHERE complex IS NOT NULL
        """).fetchall()
    return dedup_document_rows([dict(x) for x in rows])


@versioned_cache(600)
def _vitro_plan_claims() -> dict[str, str]:
    """Индекс зачёта «шифр Витро → шифр комплекта плана» (патч 23).

    Считается по ВСЕМ комплектам plan_kits — так же, как в
    _build_overview: детальный план и сводная таблица относят листы
    одному и тому же комплекту (цифры сходятся, двойных зачётов нет).
    Склейка шифров — только правилами _kit_matches_complex (патч
    22.15): сравнение строк «как есть» дало бы дубли «Нет в
    ведомости» у комплектов с другим написанием шифра (хвост,
    латиница, ГИС-дробь).

    Кэш versioned_cache: сбрасывается при изменении данных БД и при
    смене фильтра «Исключённые листы».
    """
    plan = load_plan_kits()
    plan_codes = [
        str(r["code"]) for _, r in plan.iterrows()
        if is_valid_kit_code(r["code"])
    ] if not plan.empty else []
    complexes = sorted({
        str(r.get("complex") or "").strip()
        for r in _vitro_sheet_rows() if r.get("complex")
    })
    return _vitro_claim_index(complexes, plan_codes)


def _full_sheet_codes(df: pd.DataFrame) -> pd.Series:
    """Колонка «Шифр листа» (патч 12): полный шифр листа = шифр
    комплекта + номер листа: «АТ-РД-СМИК-0-00» + «10» →
    «АТ-РД-СМИК-0-00-10» (номер берётся из полного шифра в реальных
    регистрах, поэтому склейка восстанавливает его точно). Если у
    позиции номера нет — показывается шифр комплекта."""
    kit = df["Комплект(ы)"].fillna("").astype(str).str.strip()
    no = df["sheet_no"].fillna("").astype(str).str.strip()
    codes = kit.where(no == "", kit + "-" + no)
    return codes


def _build_sheet_plan_table(overview_filtered: pd.DataFrame,
                            flt: dict,
                            date_from, date_to) -> pd.DataFrame:
    """
    Таблица Б: детальный план по листам комплекта (патч 23) — ПОЛНОЕ
    объединение плана (plan_drawings) и Витро (documents) по паре
    «комплект + номер листа»:

      * строка ведомости с номером листа всегда на месте: «В ведомости»
        = «Да», плановые даты и наименование — из ведомости;
      * строки-«шапки» ведомости (пустой номер листа) отбрасываются —
        это не листы; если у комплекта в ведомости только «шапки»,
        его листы Витро получают «Да (комплект)»;
      * лист Витро, которого нет в ведомости по паре (комплект, номер
        листа), ДОБАВЛЯЕТСЯ отдельной строкой: «В ведомости» = «Нет»,
        плановые колонки пустые, наименование/факт/статус — из Витро;
      * у каждой строки, если лист есть в Витро, заполняются
        «Фактическая дата» и «Статус листа в Витро» (A/B/C/И/
        Аннулировано);
      * документы с пустым номером листа (файлы, приложения) —
        отдельными строками, они не склеиваются ни с чем.

    Склейка шифров комплектов — ТОЛЬКО через индекс зачёта
    _vitro_plan_claims (правила _kit_matches_complex, патч 22.15):
    сравнение строк «как есть» дало бы дубли «Нет в ведомости» у
    комплектов с другим написанием шифра (хвост, латиница, ГИС-дробь).
    Дисциплина/раздел — из сводной таблицы, при наличии — из
    ведомости (теперь и для Витро-строк).
    """
    if overview_filtered.empty:
        return pd.DataFrame(columns=SHEET_PLAN_COLUMNS)

    drawings = load_plan_drawings()
    ov = overview_filtered[[
        "code", "status", "due_date", "discipline", "section",
    ]].rename(columns={"discipline": "kit_discipline",
                       "section": "kit_section"})

    # ---- 1. Строки ведомости (plan_drawings) — «В ведомости» = «Да» ----
    # Патч 24: строки-«шапки» ведомости (пустой номер листа) в детальный
    # план НЕ идут — это фантомные листы (шифр = код комплекта, статус
    # «Планируется» без смысловой нагрузки). В сводной таблице
    # комплектов такие строки остаются как были. Комплекты, у которых
    # есть только «шапки», запоминаем: их листы Витро помечаются
    # «Да (комплект)» — комплект в ведомости есть, просто без разбивки.
    header_only: set[str] = set()
    if not drawings.empty:
        df_dwg = drawings.merge(
            ov, left_on="kit_code", right_on="code", how="inner",
        ).rename(columns={
            "kit_code": "Комплект(ы)",
            "title": "Наименование листа",
            "discipline": "dwg_discipline",
            "section": "dwg_section",
        }).drop(columns=["code"])
        df_dwg["sheet_no"] = df_dwg["sheet_no"].fillna("")
        df_dwg["planned_date"] = df_dwg.get("planned_date")
        df_dwg["_no_norm"] = (
            df_dwg["sheet_no"].astype(str).map(_norm_sheet_no))
        kits_with_sheets = set(
            df_dwg.loc[df_dwg["_no_norm"] != "", "Комплект(ы)"])
        header_only = set(df_dwg["Комплект(ы)"]) - kits_with_sheets
        df_dwg = (
            df_dwg[df_dwg["_no_norm"] != ""]
            .drop(columns=["_no_norm"]).copy()
        )
        df_dwg["В ведомости"] = IN_PLAN_YES
    else:
        df_dwg = pd.DataFrame(columns=[
            "Комплект(ы)", "Наименование листа", "dwg_discipline",
            "dwg_section", "sheet_no", "planned_date", "due_date",
            "kit_discipline", "kit_section", "status", "В ведомости",
        ])

    # ---- 2. Строки Витро (documents) — «В ведомости» = «Нет» ----
    # Комплект для каждого шифра Витро — индексом зачёта (патч 22.15),
    # никаких сравнений строк: иначе «АТ-РД-КСТ2-А-00  КОНТАКТНАЯ
    # СЕТЬ …» не склеился бы со своим комплектом и дал дубли
    # «Нет в ведомости».
    claims = _vitro_plan_claims()
    valid_codes = set(overview_filtered["code"])

    def _kit_of(complex_code) -> str | None:
        """Комплект плана для шифра Витро: индекс зачёта, иначе сам
        шифр (комплект «Только в Витро»), иначе — не показываем."""
        cx = str(complex_code or "").strip()
        if cx in claims:
            return claims[cx]
        return cx if cx in valid_codes else None

    vitro_rows = _vitro_sheet_rows()
    if vitro_rows:
        df_vitro = pd.DataFrame(vitro_rows)
        df_vitro["Комплект(ы)"] = df_vitro["complex"].map(_kit_of)
        df_vitro = df_vitro[df_vitro["Комплект(ы)"].notna()].copy()
    else:
        df_vitro = pd.DataFrame()

    if not df_vitro.empty:
        df_vitro = df_vitro.rename(columns={
            "sheet_number": "sheet_no",
            "name": "Наименование листа",
            "status": "doc_status",
        })
        # дисциплина/раздел/статус комплекта — из сводной таблицы
        # (в Витро-строках этих полей нет; раньше они были пустыми)
        df_vitro = df_vitro.merge(
            ov.rename(columns={"code": "Комплект(ы)"})[[
                "Комплект(ы)", "status", "kit_discipline", "kit_section",
            ]],
            on="Комплект(ы)", how="left",
        )
        df_vitro["dwg_discipline"] = ""
        df_vitro["dwg_section"] = ""
        df_vitro["planned_date"] = None
        # плановых дат у листов без ведомости нет: иначе «срок
        # готовности комплекта» подменял бы плановую дату листа
        df_vitro["due_date"] = None
        df_vitro["fact_date"] = df_vitro["status_date"]
        # «Да (комплект)» — у комплекта в ведомости только «шапки»
        # (патч 24): комплект в ведомости есть, разбивки по листам нет
        df_vitro["В ведомости"] = df_vitro["Комплект(ы)"].apply(
            lambda c: IN_PLAN_KIT if c in header_only else IN_PLAN_NO)
        df_vitro["sheet_no"] = df_vitro["sheet_no"].fillna("")
    else:
        df_vitro = pd.DataFrame(columns=[
            "Комплект(ы)", "sheet_no", "Наименование листа", "doc_status",
            "fact_date", "planned_date", "due_date", "dwg_discipline",
            "dwg_section", "kit_discipline", "kit_section", "status",
            "В ведомости",
        ])

    # ---- 3. Склейка «план ↔ Витро» по паре (комплект, номер листа) ----
    def _pair_keys(frame: pd.DataFrame) -> pd.Series:
        """Ключ «комплект|номер листа» (номер нормализован). Строки
        без номера листа получают уникальный ключ — они не
        склеиваются ни с чем (документы-файлы, «шапки» комплектов)."""
        kit = frame["Комплект(ы)"].fillna("").astype(str).str.strip()
        no = frame["sheet_no"].fillna("").astype(str).map(_norm_sheet_no)
        keys = kit + "|" + no
        blank = no == ""
        if bool(blank.any()):
            uniq = pd.Series(
                [f"~{i}" for i in range(len(frame))], index=frame.index)
            keys = keys.where(~blank, other=uniq)
        return keys

    if not df_dwg.empty:
        df_dwg["_key"] = _pair_keys(df_dwg)
    if not df_vitro.empty:
        df_vitro["_key"] = _pair_keys(df_vitro)
        # один лист Витро на пару: если у комплекса два написания шифра
        # (базовое и с хвостом), листы склеиваются по свежей ревизии
        df_vitro = (
            df_vitro.sort_values("status_date", na_position="first")
                    .drop_duplicates("_key", keep="last")
        )

    if not df_dwg.empty and not df_vitro.empty:
        df_dwg = df_dwg.merge(
            df_vitro[["_key", "doc_status", "status_date",
                      "Наименование листа"]].rename(columns={
                          "status_date": "fact_date",
                          "Наименование листа": "vitro_name",
                      }),
            on="_key", how="left",
        )
    else:
        df_dwg["doc_status"] = ""
        df_dwg["fact_date"] = None
        df_dwg["vitro_name"] = ""

    # ---- 4. Листы Витро, которых нет в ведомости, — добавляем ----
    if df_vitro.empty or df_dwg.empty:
        df_new = df_vitro.copy()
    else:
        df_new = df_vitro[
            ~df_vitro["_key"].isin(set(df_dwg["_key"]))].copy()
    if not df_new.empty:
        df_new["vitro_name"] = ""

    common_cols = [
        "Комплект(ы)", "sheet_no", "Наименование листа", "planned_date",
        "due_date", "doc_status", "fact_date", "dwg_discipline",
        "dwg_section", "kit_discipline", "kit_section", "status",
        "В ведомости", "vitro_name",
    ]
    frames = []
    for frame in (df_dwg, df_new):
        if frame is None or frame.empty:
            continue
        part = frame.copy()
        for col in common_cols:
            if col not in part.columns:
                part[col] = "" if col not in (
                    "planned_date", "due_date", "fact_date") else None
        frames.append(part[common_cols])
    if not frames:
        return pd.DataFrame(columns=SHEET_PLAN_COLUMNS)
    df = pd.concat(frames, ignore_index=True)

    # ---- 5. Наименование: ведомость, иначе название листа из Витро ----
    df["Наименование листа"] = (
        df["Наименование листа"].fillna("").astype(str))
    empty_name = df["Наименование листа"].str.strip() == ""
    if bool(empty_name.any()):
        df.loc[empty_name, "Наименование листа"] = (
            df.loc[empty_name, "vitro_name"].fillna("").astype(str))

    # ---- 6. Дисциплина/раздел: строка ведомости, иначе комплект ----
    kit_disc = df["kit_discipline"].fillna("").astype(str)
    kit_sect = df["kit_section"].fillna("").astype(str)
    row_disc = df["dwg_discipline"].fillna("").astype(str)
    row_sect = df["dwg_section"].fillna("").astype(str)
    df["Дисциплина"] = row_disc.where(row_disc != "", kit_disc)
    df["Раздел"] = row_sect.where(row_sect != "", kit_sect)

    # ---- Стандартные фильтры ----
    if flt["disc"]:
        df = df[df["Дисциплина"].isin(flt["disc"])]
    if flt["section"]:
        df = df[df["Раздел"].isin(flt["section"])]
    if flt["kits"]:
        df = df[df["Комплект(ы)"].isin(flt["kits"])]
    if flt["block_codes"]:
        blocks = df["Комплект(ы)"].apply(_extract_4th_block)
        df = df[blocks.isin(flt["block_codes"])]
    if flt["marka"]:
        m = flt["marka"].strip().upper()
        if m:
            df = df[df["Комплект(ы)"].apply(_extract_2nd_block) == m]
    kit_status = flt["extra"].get("kit_status", ())
    if kit_status:
        df = df[df["status"].isin(kit_status)]

    # ---- Дата позиции: плановая дата листа или срок комплекта ----
    df["_date"] = df["planned_date"].where(
        df["planned_date"].notna() & (df["planned_date"] != ""),
        df["due_date"],
    )

    only_dated = flt["extra"].get("only_dated", False)
    if only_dated:
        df = df[df["_date"].notna()]

    # ---- Период ----
    if date_from or date_to:
        df = df[df["_date"].notna()]
        if date_from:
            iso = df["_date"].astype(str).str.slice(0, 10)
            df = df[iso >= date_from.isoformat()]
        if date_to:
            iso = df["_date"].astype(str).str.slice(0, 10)
            df = df[iso <= date_to.isoformat()]

    if df.empty:
        return pd.DataFrame(columns=SHEET_PLAN_COLUMNS)

    # ---- Фактическая дата и статус выдачи ----
    # Фактическая дата — status_date свежей ревизии листа из уже
    # дедуплицированных строк Витро (тот же MAX(status_date), что давал
    # _vitro_sheet_dates, но без потери строк с пустым номером и без
    # расхождений в написании шифра комплекта).
    fact = df["fact_date"].apply(_iso_to_date)

    def _issue_status(d) -> str:
        """«Выдан», если лист загружен в Витро (есть фактическая дата),
        иначе «Планируется» (патч 09)."""
        if d is None:
            return STATUS_PLANNED
        try:
            if pd.isna(d):
                return STATUS_PLANNED
        except (TypeError, ValueError):
            pass
        return STATUS_ISSUED

    out = pd.DataFrame({
        "Дисциплина": df["Дисциплина"],
        "Раздел": df["Раздел"],
        "Комплект(ы)": df["Комплект(ы)"],
        "Номер листа": df["sheet_no"].fillna("").astype(str).str.strip(),
        "Шифр листа": _full_sheet_codes(df),
        "Наименование листа": df["Наименование листа"].fillna(""),
        "Плановая дата": df["_date"].apply(_iso_to_date),
        "Фактическая дата": fact,
        "Статус выдачи": fact.map(_issue_status),
        "В ведомости": df["В ведомости"].fillna(IN_PLAN_NO).astype(str),
        "Статус листа в Витро": df["doc_status"].fillna("").astype(str),
    })
    out = out.sort_values(
        ["Дисциплина", "Раздел", "Комплект(ы)", "Номер листа"],
    ).reset_index(drop=True)
    return out


# ---------------------------------------------------------------------------
#  Секции 5–6: детальные таблицы + выгрузка в Excel
# ---------------------------------------------------------------------------
def _period_label(date_from, date_to) -> str:
    """Человекочитаемая подпись периода для выгрузки и подписей."""
    if date_from or date_to:
        return (f"{date_from.strftime('%d.%m.%Y') if date_from else '…'} — "
                f"{date_to.strftime('%d.%m.%Y') if date_to else '…'}")
    return "все даты"


def _render_export_button(sheets_table: pd.DataFrame,
                          period_label: str) -> None:
    """Плашка выгрузки: Excel с листом «Листы» (таблица Б) и служебным
    листом «Параметры выгрузки», с учётом фильтров и периода
    (патч 09: лист «Комплекты» удалён вместе с таблицей А)."""
    export_bytes = build_plan_export(
        sheets_table, period_label=period_label)
    st.download_button(
        "📥 Выгрузить в Excel: лист «Листы»",
        data=export_bytes,
        file_name=export_filename("План выдачи, листы"),
        mime=MIME_XLSX,
        width='content',
        key="plan_export_excel",
        help="Файл повторяет таблицу «Детальный план по листам "
             "комплекта» с учётом фильтров и периода; второй лист — "
             "параметры формирования.",
    )
    st.caption(f"Период выгрузки: **{period_label}**.")


def _render_sheet_plan_table(sheets_table: pd.DataFrame,
                             period_label: str) -> None:
    """Детальный план по листам комплекта — единственная детальная
    таблица (патч 09). Патч 23: полное объединение ведомости и Витро
    (колонки «В ведомости» и «Статус листа в Витро»)."""
    st.markdown("##### 🗓 Детальный план по листам комплекта")

    if sheets_table.empty:
        st.info(
            "Нет позиций листов по выбранным фильтрам/периоду. "
            "Измените фильтры или период либо загрузите ведомости "
            "чертежей в блоке «📥 Вводные данные»."
        )
        return

    n = len(sheets_table)
    st.caption(f"Строк: **{n}** · период: **{period_label}**")
    st.caption(
        "«В ведомости» = «Да» — позиция ведомости чертежей; «Нет» — "
        "лист есть только в Витро; «Да (комплект)» — комплект есть в "
        "ведомости, но без разбивки по листам. «Статус листа в Витро» — "
        "A / B / C / И / Аннулировано."
    )
    if n > MAX_DETAIL_ROWS:
        st.caption(
            f"Показаны первые **{MAX_DETAIL_ROWS}** строк из **{n}** — "
            "полный объём в Excel-выгрузке."
        )

    shown = sheets_table.head(MAX_DETAIL_ROWS)
    st.dataframe(
        groups.zebra_only(shown),
        width='stretch',
        hide_index=True,
        height=min(max(len(shown) * 44 + 40, 300), 900),
        row_height=44,
        column_config={
            "Дисциплина": st.column_config.TextColumn(width=110),
            "Раздел": st.column_config.TextColumn(width=100),
            "Комплект(ы)": st.column_config.TextColumn(width=240),
            "Номер листа": st.column_config.TextColumn(width=100),
            "Шифр листа": st.column_config.TextColumn(
                width=260,
                help="Полный шифр листа: шифр комплекта + номер листа.",
            ),
            "Наименование листа": st.column_config.TextColumn(width=480),
            "Плановая дата": st.column_config.DateColumn(
                format="DD.MM.YYYY", width=130),
            "Фактическая дата": st.column_config.DateColumn(
                "Фактическая дата",
                format="DD.MM.YYYY", width=140,
                help="Дата статуса листа в Витро (если лист загружен).",
            ),
            "Статус выдачи": st.column_config.TextColumn(
                width=120,
                help="«Выдан» — лист загружен в Витро (есть фактическая "
                     "дата); «Планируется» — ещё не загружен.",
            ),
            "В ведомости": st.column_config.TextColumn(
                width=110,
                help="«Да» — позиция есть в ведомости чертежей; "
                     "«Нет» — лист добавлен из Витро.",
            ),
            "Статус листа в Витро": st.column_config.TextColumn(
                width=150,
                help="Статус листа в Витро: A / B / C / И / "
                     "Аннулировано. Пусто — листа нет в Витро.",
            ),
        },
    )


# ---------------------------------------------------------------------------
#  Секция 0. Импорт ведомостей
# ---------------------------------------------------------------------------
def _prune_plan_kits(keep_codes: set[str]) -> int:
    """Удаляет из plan_kits комплекты, которых НЕТ в keep_codes,
    вместе с их чертежами (патч 12 — режим «Заменить план»).

    Зачем: upsert_plan_kits только добавляет/обновляет записи, поэтому
    комплекты из старых загрузок (в т. ч. мусорные шифры с запятыми/
    точками и дубль-написания латиницей) оставались в базе навсегда,
    и бублик «Комплектов всего» показывал 541 вместо 471.
    Сначала удаляются чертежи (FK plan_drawings.kit_code), затем сами
    комплекты. Возвращает число удалённых комплектов.

    Патч 13: шифры, не проходящие is_valid_kit_code, удаляются
    ВСЕГДА (даже если вдруг попали в keep) — исторический мусор
    («АТ-РД-КЖ1,2-С-П2.3.ВР») не должен переживать пересохранение.
    """
    keep = {c for c in (keep_codes or set())
            if c and is_valid_kit_code(c)}
    with get_conn() as conn:
        existing = [r["code"] for r in
                    conn.execute("SELECT code FROM plan_kits")]
        stale = [c for c in existing
                 if c not in keep or not is_valid_kit_code(c)]
        if not stale:
            return 0
        ph = ",".join("?" * len(stale))
        conn.execute(
            f"DELETE FROM plan_drawings WHERE kit_code IN ({ph})",
            tuple(stale))
        conn.execute(
            f"DELETE FROM plan_kits WHERE code IN ({ph})", tuple(stale))
    return len(stale)


def _norm_kit_rows(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """Нормализация и валидация шифров перед записью в plan_kits
    (патч 12): каждый шифр проходит _kit_code_of (верхний регистр,
    латинские двойники → кириллица, строгое регулярное выражение).
    Строки с невалидным шифром отбрасываются со счётчиком.
    Возвращает (строки, предупреждения)."""
    out: list[dict] = []
    dropped: list[str] = []
    for r in rows or []:
        code = _kit_code_of(r.get("code"))
        if not code:
            dropped.append(str(r.get("code") or ""))
            continue
        out.append(dict(r, code=code))
    warns: list[str] = []
    if dropped:
        examples = "; ".join(f"«{d[:40]}»" for d in dropped[:3])
        more = " …" if len(dropped) > 3 else ""
        warns.append(
            f"Отброшено строк с некорректным шифром комплекта: "
            f"{len(dropped)} ({examples}{more}).")
    return out, warns


def _render_import_block() -> None:
    with st.expander("📥 Вводные данные: ведомости (Excel)", expanded=False):
        st.caption(
            "Загрузите **Ведомость основных комплектов** и **ведомости "
            "чертежей** в формате Excel. Колонки распознаются по названиям "
            "(«Шифр комплекта», «Номер листа», «Название листа», «Шифр "
            "листа» и т. п.) — порядок и лишние колонки не мешают; подходят "
            "и реальные регистры «Комплекты чертежей» с шапками комплектов "
            "и приложениями (СО/ВР/П). Повторная загрузка ведомости "
            "комплектов обновляет шифры; повторная загрузка ведомости "
            "чертежей **заменяет** чертежи указанных в ней комплектов."
        )

        c1, c2 = st.columns(2)

        with c1:
            up_kits = st.file_uploader(
                "Ведомость основных комплектов (Excel)",
                type=["xlsx", "xlsm", "xltx"],
                accept_multiple_files=True,
                key="plan_up_kits",
            )

        with c2:
            up_drawings = st.file_uploader(
                "Ведомости чертежей комплектов (Excel)",
                type=["xlsx", "xlsm", "xltx"],
                accept_multiple_files=True,
                key="plan_up_drawings",
            )
            default_kit = st.text_input(
                "Шифр комплекта (если в файлах нет колонки «Шифр»)",
                placeholder="например: АТ-РД-КЖ1-1-00",
                key="plan_default_kit",
                help="Если ведомость чертежей сделана для одного комплекта "
                     "без колонки шифра — укажите его здесь. Можно вводить "
                     "несколько через запятую (лист = шифр по порядку).",
            )

        # ---- Разбор ведомости комплектов ----
        kits_rows: list[dict] = []
        kits_warnings: list[str] = []
        if up_kits:
            for f in up_kits:
                r, w = parse_kits_workbook(f.getvalue(), f.name)
                kits_rows += r
                kits_warnings += w
            if kits_rows:
                st.markdown(
                    f"**Ведомость комплектов:** распознано строк — "
                    f"**{len(kits_rows)}**")
                df_kits = pd.DataFrame(kits_rows).head(300)
                st.dataframe(
                    groups.zebra_only(df_kits.rename(columns={
                        "code": "Шифр комплекта",
                        "name": "Наименование комплекта",
                        "discipline": "Дисциплина",
                        "section": "Раздел",
                        "plan_status": "Статус",
                        "due_date": "Срок готовности",
                        "due_comment": "Пояснение",
                        "updated_at": "Обновлён",
                        "updated_by": "Кем",
                    })),
                    width='stretch', hide_index=True, height=200,
                    column_config={
                        "Шифр комплекта": st.column_config.TextColumn(
                            width=240),
                        "Наименование комплекта": st.column_config.TextColumn(
                            width=420),
                        "Дисциплина": st.column_config.TextColumn(width=110),
                        "Раздел": st.column_config.TextColumn(width=100),
                        "Статус": st.column_config.TextColumn(width=170),
                        "Срок готовности": st.column_config.TextColumn(
                            width=140),
                        "Пояснение": st.column_config.TextColumn(width=300),
                        "Обновлён": st.column_config.TextColumn(width=150),
                        "Кем": st.column_config.TextColumn(width=140),
                    })
                replace_plan = st.checkbox(
                    "🔄 Заменить план: удалить комплекты, которых "
                    "нет в загружаемой ведомости",
                    value=False, key="plan_replace_kits",
                    help="Перед сохранением из плана удаляются "
                         "комплекты (и их чертежи), отсутствующие в "
                         "загружаемой ведомости. Включайте при "
                         "повторной загрузке ПОЛНОЙ ведомости — "
                         "старые записи (в т. ч. мусорные шифры и "
                         "дубль-написания) не смешаются с новыми. "
                         "Для частичной ведомости оставьте "
                         "выключенным.",
                )
                if st.button("💾 Сохранить комплекты в план",
                             type="primary", key="plan_save_kits"):
                    user = ensure_user()
                    if user:
                        try:
                            norm_rows, norm_warns = _norm_kit_rows(kits_rows)
                            removed = 0
                            if replace_plan:
                                removed = _prune_plan_kits(
                                    {r["code"] for r in norm_rows})
                            n = upsert_plan_kits(norm_rows, user)
                            for w in norm_warns:
                                st.warning(w)
                            msg = f"✅ Сохранено комплектов: {n}"
                            if removed:
                                msg += f" · удалено устаревших: {removed}"
                            st.success(msg)
                            files_str = ", ".join(f.name for f in up_kits)
                            log_event("plan_import",
                                      f"Ведомость комплектов: {n} строк; "
                                      f"файлы: {files_str}", rows=n)
                            save_warns = kits_warnings + norm_warns
                            if save_warns:
                                log_event(
                                    "plan_import",
                                    "Замечания разбора (комплекты):\n• "
                                    + "\n• ".join(save_warns),
                                    rows=n, status="WARN")
                            st.rerun()
                        except Exception as e:
                            st.error(f"ОШИБКА БД при сохранении комплектов: {e}")
                            st.stop()
            else:
                st.info("Строки комплектов не распознаны.")

        # ---- Разбор ведомостей чертежей ----
        drawings_rows: list[dict] = []
        drawings_warnings: list[str] = []
        drawings_kits: dict[str, str] = {}
        if up_drawings:
            # Поддержка «один файл = один комплект»: если файлов несколько
            # и колонки шифра нет, применяется шифр по порядку файлов.
            # Патч 12: ручной шифр проходит ту же нормализацию/валидацию,
            # что и ведомости (_kit_code_of) — мусор в план не попадёт.
            default_codes = []
            for c in (default_kit or "").split(","):
                code = _kit_code_of(c)
                if code:
                    default_codes.append(code)
            for idx, f in enumerate(up_drawings):
                dk = default_codes[idx] if idx < len(default_codes) else \
                    (default_codes[0] if len(default_codes) == 1 else "")
                r, w, k = parse_drawings_workbook(f.getvalue(), f.name, dk)
                drawings_rows += r
                drawings_warnings += w
                for code, kname in k.items():
                    # название берём из шапки комплекта; пустое не затираем
                    if kname and not drawings_kits.get(code):
                        drawings_kits[code] = kname
                    drawings_kits.setdefault(code, drawings_kits.get(code, ""))
            if drawings_rows:
                n_drw = sum(int(r["qty"]) for r in drawings_rows)
                st.markdown(
                    f"**Ведомости чертежей:** распознано листов — "
                    f"**{len(drawings_rows)}** ({n_drw} чертежей), "
                    f"комплектов — **{len({r['kit_code'] for r in drawings_rows})}**")
                df_drw = pd.DataFrame(drawings_rows).head(300)
                if "qty" in df_drw.columns:
                    df_drw = df_drw.rename(columns={"qty": "Кол-во"})
                if "sheet_no" in df_drw.columns:
                    df_drw = df_drw.rename(columns={"sheet_no": "Номер листа"})
                if "title" in df_drw.columns:
                    df_drw = df_drw.rename(columns={"title": "Наименование чертежа"})
                st.dataframe(
                    groups.zebra_only(df_drw.rename(columns={
                        "kit_code": "Шифр комплекта",
                        "planned_date": "Плановая дата",
                        "discipline": "Дисциплина",
                        "section": "Раздел",
                        "source_file": "Файл",
                    })),
                    width='stretch', hide_index=True, height=200,
                    column_config={
                        "Шифр комплекта": st.column_config.TextColumn(
                            width=240),
                        "Номер листа": st.column_config.TextColumn(width=100),
                        "Наименование чертежа": st.column_config.TextColumn(
                            width=480),
                        "Плановая дата": st.column_config.TextColumn(
                            width=130),
                        "Дисциплина": st.column_config.TextColumn(width=110),
                        "Раздел": st.column_config.TextColumn(width=100),
                        "Файл": st.column_config.TextColumn(width=260),
                    })
                if st.button("💾 Сохранить чертежи в план",
                             type="primary", key="plan_save_drawings"):
                    user = ensure_user()
                    if user:
                        try:
                            # Патч 21.1: НЕ создавать новые комплекты
                            # из файлов чертежей. Обновляем plan_kits
                            # только для тех шифров, которые уже есть
                            # в ведомости основных комплектов.
                            with get_conn() as conn:
                                existing_codes = {
                                    r["code"] for r in
                                    conn.execute(
                                        "SELECT code FROM plan_kits"
                                    )
                                }
                            filtered_kits = {
                                c: n for c, n in drawings_kits.items()
                                if c in existing_codes
                            }
                            # Фильтруем чертежи: только для существующих комплектов
                            drawings_rows = [
                                r for r in drawings_rows
                                if r["kit_code"] in existing_codes
                            ]
                            stub_rows, stub_warns = _norm_kit_rows(
                                [{"code": c, "name": n} for c, n
                                 in filtered_kits.items()])
                            for w in stub_warns:
                                st.warning(w)
                            if stub_rows:
                                upsert_plan_kits(stub_rows, user)
                            n = replace_plan_drawings_for_kits(drawings_rows, user)
                            n_kits = len({r["kit_code"] for r in drawings_rows})
                            skipped = len(drawings_kits) - len(filtered_kits)
                            msg = f"✅ Сохранено листов: {n} ({n_kits} компл.)"
                            if skipped:
                                msg += f" · пропущено новых комплектов: {skipped}"
                            st.success(msg)
                            files_str = ", ".join(f.name for f in up_drawings)
                            log_event("plan_import",
                                      f"Ведомости чертежей: {n} листов; "
                                      f"файлы: {files_str}", rows=n)
                            save_warns = drawings_warnings + stub_warns
                            if save_warns:
                                log_event(
                                    "plan_import",
                                    "Замечания разбора (чертежи):\n• "
                                    + "\n• ".join(save_warns),
                                    rows=n, status="WARN")
                            st.rerun()
                        except Exception as e:
                            st.error(f"ОШИБКА БД при сохранении чертежей: {e}")
                            st.stop()
            else:
                st.info("Строки чертежей не распознаны.")

        # ---- Предупреждения разбора (патч 13) ----
        # Сохраняем в session_state: блок «⚠️ Замечания последней
        # загрузки» отображается СНАРУЖИ экспандера «Вводные данные»
        # и переживает любые рераны вкладки. Полная история — в журнале.
        all_warnings = kits_warnings + drawings_warnings
        if all_warnings:
            st.session_state["plan_import_warnings"] = {
                "time": datetime.now().strftime("%d.%m.%Y %H:%M"),
                "items": all_warnings,
            }
            st.caption(
                f"⚠️ Замечаний разбора: {len(all_warnings)} — см. блок "
                "«⚠️ Замечания последней загрузки» под панелью вводных."
            )

        # ---- Опасная зона ----
        st.divider()
        confirm = st.text_input(
            "Очистить план целиком: введите DELETE",
            key="plan_confirm_clear",
            help="Удалит все комплекты и чертежи плана. Данные Витро "
                 "не затрагиваются.",
        )
        if st.button("🗑 Очистить план", key="plan_clear_btn",
                     disabled=confirm != "DELETE"):
            user = ensure_user()
            if user:
                clear_plan()
                log_event("plan_clear",
                          f"План выдачи очищен. Пользователь: {user}")
                st.success("План очищен.")
                st.rerun()


# ---------------------------------------------------------------------------
#  Патч 13: замечания последней загрузки + журнал загрузок
# ---------------------------------------------------------------------------
def _render_last_warnings() -> None:
    """Блок «⚠️ Замечания последней загрузки» (патч 13).

    Раньше st.warning от парсера жил только до следующего рерана,
    а при F5 исчезал вместе с загруженными файлами — пользователь
    не мог прочитать, ЧТО было отброшено. Список предупреждений
    теперь хранится в st.session_state (переживает рераны) и
    отображается отдельным блоком вне экспандера «Вводные данные».
    После F5 (новая сессия) историю можно посмотреть в «📜 Журнал
    загрузок» — предупреждения пишутся в таблицу log при сохранении.
    """
    w = st.session_state.get("plan_import_warnings") or {}
    items = w.get("items") or []
    if not items:
        return
    with st.expander(
            f"⚠️ Замечания последней загрузки ({len(items)})",
            expanded=True):
        st.caption(
            f"Загрузка от {w.get('time', '—')}. Блок остаётся до "
            "следующей загрузки; полная история — в «📜 Журнал загрузок»."
        )
        for x in items[:50]:
            st.write(f"- {x}")


def _build_import_log_rows(rows) -> pd.DataFrame:
    """Строки журнала загрузок из выборки log (патч 22.5).

    Вынесено из _render_import_log, чтобы покрыть тестом баг
    pyarrow: пустое «Строк» подставлялось как "", а колонка рендерится
    NumberColumn → ArrowInvalid «Could not convert '' … to int64».
    Теперь пустое значение — None (пропуск), и колонка приводится к
    nullable-целому Int64, чтобы Excel-выгрузка и st.dataframe видели
    целые числа, а не 42.0. Нечисловой/дробный log.rows тоже становится
    пропуском: журнал диагностический, одна кривая запись не должна
    валить вкладку.
    """
    data = [{
        "Дата (МСК)": r["timestamp"] or "",
        "Событие": ("Очистка плана" if r["event"] == "plan_clear"
                    else "Загрузка ведомости"),
        "Строк": r["rows"] if r["rows"] else None,
        "Статус": r["status"] or "OK",
        "Сообщение": str(r["message"] or "").replace("\n", " · "),
    } for r in rows]
    if data:
        df = pd.DataFrame(data)
        # NULL в log.rows и события без числа строк (plan_clear) —
        # пропуски, а не ноль: 0 значил бы «распознано 0 строк».
        # SQLite не проверяет типы INTEGER-колонок, поэтому в log.rows
        # может лежать текст или дробь: нечисловое → пропуск (журнал
        # диагностический — из-за одной кривой записи вкладка падать
        # не должна), дробное → тоже пропуск (число строк целое).
        vals = pd.to_numeric(df["Строк"], errors="coerce")
        vals = vals.where(vals.isna() | (vals % 1 == 0))
        df["Строк"] = vals.astype("Int64")
        return df
    return pd.DataFrame(columns=["Дата (МСК)", "Событие", "Строк",
                                 "Статус", "Сообщение"])


def _render_import_log() -> None:
    """Блок «📜 Журнал загрузок» (патч 13): последние события
    plan_import / plan_clear из таблицы log.

    Показывает: дату (МСК), имя файла/сообщение, число распознанных
    строк и предупреждения (отдельные записи со статусом WARN).
    В отличие от st.warning и session_state журнал хранится в БД
    и переживает перезагрузку страницы (F5) и перезапуск приложения.
    """
    try:
        with get_conn() as conn:
            rows = conn.execute("""
                SELECT timestamp, event, message, rows, status
                FROM log
                WHERE event IN ('plan_import', 'plan_clear')
                ORDER BY rowid DESC
                LIMIT 30
            """).fetchall()
    except Exception:
        return  # таблицы log ещё нет (старая БД без init_db) — молча
    df_log = _build_import_log_rows(rows)
    with st.expander(
            f"📜 Журнал загрузок (последние {len(df_log) or 0} записей)",
            expanded=False):
        if df_log.empty:
            st.caption("Записей ещё нет — загрузите ведомости.")
            return

        # «Дата (МСК)» — настоящий datetime, а не ISO-текст `2026-11-19T18:40:00`
        # (как в «Авторах»). `log.timestamp` пишет `time_utils.msk_now_str()`,
        # то есть время УЖЕ московское — идём «МСК-путём» и не сдвигаем на +3.
        # Контракт `_build_import_log_rows` не меняем: там дата остаётся
        # строкой (её проверяет `scripts/test_patch22_5.py`).
        df_log = df_log.copy()
        df_log["Дата (МСК)"] = db_to_msk(df_log["Дата (МСК)"],
                                        already_msk=True)

        st.dataframe(
            groups.zebra_only(df_log),
            width='stretch', hide_index=True,
            height=min(max(len(df_log) * 36 + 40, 200), 420),
            column_config={
                "Дата (МСК)": st.column_config.DatetimeColumn(
                    "Дата (МСК)",
                    format=TABLE_DISPLAY_FMT,
                    timezone=MSK_TZ_NAME,
                    width=150,
                    help="Дата и время события по московскому времени",
                ),
                "Событие": st.column_config.TextColumn(width=120),
                "Строк": st.column_config.NumberColumn(width=90),
                "Статус": st.column_config.TextColumn(width=110),
                "Сообщение": st.column_config.TextColumn(width=480),
            },
        )
        st.caption(
            "Записи создаются при сохранении ведомостей и очистке плана; "
            "предупреждения парсера пишутся отдельными строками "
            "(Статус = WARN). Переживает F5 и перезапуск приложения."
        )


# ===========================================================================
#  Точка входа
# ===========================================================================
def render():
    st.header("📅 План выдачи комплектов")
    st.caption(
        "План выдачи всех комплектов РД: загруженных в Витро и "
        "планируемых к загрузке — на основании ведомостей Excel. "
        "Данные плана общие для всех пользователей приложения."
    )

    # ---- 1. Фильтры (единый стандарт) ----
    flt = _render_filters()

    # ---- 2. Период «с / по» — сразу под фильтрами, до общей таблицы ----
    date_from, date_to = _render_period_block()

    include_vitro_only = st.checkbox(
        "Включить комплекты, загруженные в Витро, но отсутствующие "
        "в ведомостях",
        value=True, key="plan_include_vitro_only",
        help="«Только в Витро» — комплекты есть в базе Витро, но их нет "
             "в загруженных ведомостях. Срок готовности для них можно "
             "назначить в сводной таблице.",
    )

    overview_all = _build_overview(include_vitro_only)
    overview_filtered = _apply_overview_filters(overview_all, flt)

    st.divider()

    # ---- 3. Бублики — сразу после фильтров и периода, ДО таблиц ----
    _render_donuts(overview_filtered)

    st.divider()

    # ---- 4. Сводный план готовности комплектов и выданных листов ----
    # Период применяется и к сводной таблице (по «Сроку готовности»).
    _render_overview_table(overview_filtered, date_from, date_to)

    st.divider()

    # ---- 5. Детальный план по листам комплекта ----
    # (Таблица по комплектам удалена в патче 09 — дублировала сводную.)
    sheets_table = _build_sheet_plan_table(
        overview_filtered, flt, date_from, date_to)

    period_label = _period_label(date_from, date_to)
    _render_sheet_plan_table(sheets_table, period_label)

    st.divider()

    # ---- 6. Выгрузка в Excel ----
    _render_export_button(sheets_table, period_label)

    st.divider()

    # ---- 7. Вводные данные + журнал загрузок — в самом низу (патч 17):
    #         служебные блоки не отодвигают рабочие таблицы ----
    _render_import_block()

    # ---- Патч 13: замечания последней загрузки (переживают рераны) ----
    _render_last_warnings()

    # ---- Патч 13: журнал загрузок (переживает F5, данные из БД) ----
    _render_import_log()
