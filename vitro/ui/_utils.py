# vitro/text_utils.py
"""
Утилиты для работы с текстом.

Основное назначение — нормализация имён листов РД, которые могут
храниться в SharePoint как в латинице, так и в кириллице.
Визуально одинаковые символы (C/С, P/Р, A/А и т. д.) — разные байты,
поэтому наивная группировка «разваливает» один лист на два.
"""

import re
from datetime import datetime

import streamlit as st

from vitro import config as _config

# ---------------------------------------------------------------------------
#  Таблица гомоглифов: кириллица → латиница
# ---------------------------------------------------------------------------
_HOMOGLYPHS = {
    # Заглавные
    "А": "A", "В": "B", "С": "C", "Е": "E", "Н": "H",
    "К": "K", "М": "M", "О": "O", "Р": "P", "Т": "T",
    "Х": "X", "У": "Y",
    # Строчные
    "а": "a", "в": "b", "с": "c", "е": "e", "н": "h",
    "к": "k", "м": "m", "о": "o", "р": "p", "т": "t",
    "х": "x", "у": "y",
}


def normalize_homoglyphs(s: str) -> str:
    """
    Заменяет визуально похожие кириллические символы на латинские.

    ВАЖНО: используется ТОЛЬКО для ключа группировки.
    Оригинальные имена листов можно показывать как есть.
    """
    if not s:
        return s
    return "".join(_HOMOGLYPHS.get(ch, ch) for ch in str(s))


def clean_leaf_key(leaf) -> str:
    """
    Возвращает нормализованный ключ листа:
      1. Убирает расширение .pdf / .PDF.
      2. Заменяет кириллические гомоглифы на латинские.

    Используется для сопоставления листов между `documents` и `comments`.
    """
    if not leaf:
        return ""
    s = str(leaf)
    # Убираем .pdf (в обоих регистрах)
    if s.lower().endswith(".pdf"):
        s = s[:-4]
    return normalize_homoglyphs(s)


# ---------------------------------------------------------------------------
#  Единое имя файла выгрузки
# ---------------------------------------------------------------------------
#: Символы, запрещённые в именах файлов Windows (и ломающие мессенджеры).
_FORBIDDEN_CHARS = '\\/:*?"<>|'

#: Максимум символов на полное название объекта из `.env` (до сокращения).
PROJECT_NAME_MAX_LEN = 100

#: Максимум символов на КОРОТКОЕ название объекта в имени файла.
PROJECT_NAME_SHORT_MAX_LEN = 40

#: Максимум символов на имя файла целиком (Windows, вложения, архивы).
#: 120 — с запасом для почты и мессенджеров; владелец просил «чтобы
#: имя было читаемым, а не на пол-экрана».
EXPORT_FILENAME_MAX_LEN = 120

#: Формат даты-штампа в имени файла.
EXPORT_STAMP_FORMAT = "%Y%m%d_%H%M"


def _sanitize_filename_part(value, max_len: int | None = None) -> str:
    """
    Приводит одну часть имени файла к безопасному виду:

    * `\\ / : * ? " < > |` → `_`;
    * переводы строк, табуляция и повторные пробелы → один пробел;
    * края обрезаются, точки и подчёркивания по краям убираются;
    * при `max_len` — обрезка с обрезкой хвостового пробела.
    """
    s = str(value if value is not None else "")
    s = s.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    s = "".join(ch if ch not in _FORBIDDEN_CHARS else "_" for ch in s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip("._ ").strip()
    if max_len is not None and max_len > 0 and len(s) > max_len:
        s = s[:max_len].strip("._ ").strip()
    return s


def _cut_at_word_boundary(text, max_len: int) -> str:
    """
    Обрезает строку до `max_len` символов по границе слова.

    Последнее неполное слово отбрасывается, хвостовая пунктуация
    («центр,») снимается: в имени файла она не нужна.
    """
    s = str(text if text is not None else "").strip()
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    pos = cut.rfind(" ")
    if pos > 0:
        cut = cut[:pos]
    cut = cut.rstrip(" .,;:—–-").strip()
    # Страховка: если от строки ничего не осталось — режем «как есть».
    return cut or s[:max_len].strip()


def project_name_short() -> str:
    """
    Короткое название объекта для имён файлов.

    Приоритет:

    1. `PROJECT_NAME_SHORT` из `.env` (если задано) — владелец сам выбрал
       формулировку, её и берём;
    2. иначе — первые `PROJECT_NAME_SHORT_MAX_LEN` символов `PROJECT_NAME`,
       обрезанные по границе слова;
    3. если не задано ничего — пустая строка (имя файла без префикса
       объекта, как раньше).

    Длина результата не превышает `PROJECT_NAME_SHORT_MAX_LEN`.
    """
    short = _sanitize_filename_part(
        getattr(_config, "PROJECT_NAME_SHORT", ""))
    if short:
        return _cut_at_word_boundary(short, PROJECT_NAME_SHORT_MAX_LEN)

    full = _sanitize_filename_part(
        getattr(_config, "PROJECT_NAME", ""), PROJECT_NAME_MAX_LEN)
    return _cut_at_word_boundary(full, PROJECT_NAME_SHORT_MAX_LEN)


def export_filename(what: str, ext: str = "xlsx", stamp: bool = True) -> str:
    """
    Единое имя файла любой выгрузки приложения.

    Формат::

        <PROJECT_CODE>_<PROJECT_NAME_SHORT>_<what>_<ГГГГММДД_ЧЧММ>.<ext>

    * `what` — короткое человекочитаемое описание содержимого
      («Отчет по замечаниям КЖ», «Сводный план», «СО ВОР»…);
    * `stamp=False` — без даты-штампа (для имён, где дата уже есть);
    * `<PROJECT_NAME_SHORT>` — короткое название объекта из
      `project_name_short()` (`PROJECT_NAME_SHORT` из `.env`, иначе первые
      40 символов `PROJECT_NAME` по границе слова);
    * если `PROJECT_CODE` и `PROJECT_NAME*` пусты (старый `.env` на сервере),
      возвращается прежний вид — без префикса: `<what>_<дата>.<ext>`.

    Гарантии: запрещённые символы заменены, короткое название объекта —
    не длиннее `PROJECT_NAME_SHORT_MAX_LEN`, имя файла целиком — не длиннее
    `EXPORT_FILENAME_MAX_LEN` символов.
    """
    ext = str(ext or "").strip().lstrip(".").strip().lower() or "xlsx"
    suffix = f".{ext}"

    code = _sanitize_filename_part(getattr(_config, "PROJECT_CODE", ""))
    obj = project_name_short()
    desc = _sanitize_filename_part(what) or "выгрузка"
    tail = [datetime.now().strftime(EXPORT_STAMP_FORMAT)] if stamp else []
    head = [part for part in (code, obj) if part]

    budget = EXPORT_FILENAME_MAX_LEN - len(suffix)
    stem = "_".join(head + [desc] + tail)

    # Длинное имя: сначала урезаем описание, затем название объекта,
    # и только в крайнем случае — всё вместе (код проекта не трогаем).
    if len(stem) > budget:
        overflow = len(stem) - budget
        if len(desc) > 1:
            cut = min(len(desc) - 1, overflow)
            desc = desc[:len(desc) - cut].strip("._ ").strip() or desc[:1]
            stem = "_".join(head + [desc] + tail)
        if len(stem) > budget and obj:
            cut = min(len(obj) - 1, len(stem) - budget)
            if cut > 0:
                obj = obj[:len(obj) - cut].strip("._ ").strip() or obj[:1]
                head = [part for part in (code, obj) if part]
                stem = "_".join(head + [desc] + tail)
        if len(stem) > budget:
            stem = stem[:budget].strip("._ ").strip() or "выгрузка"
    return stem + suffix


def download_plotly(fig, filename_base: str, key_suffix: str,
                    width: int = 1200, height: int = 700,
                    scale: float = 1.5):
    """
    Универсальная кнопка скачивания Plotly-графика в PNG.

    fig           — plotly-фигура
    filename_base — описание содержимого без расширения (например,
                    «Отстающие по разбору»); префикс проекта, санитизация
                    и дата добавляются `export_filename`
    key_suffix    — уникальный ключ для Streamlit (чтобы не было DuplicateElementId)
    width/height  — размер PNG в пикселях
    scale         — масштаб (1.5 = retina-качество)

    Требует установленный `kaleido`. Если его нет — покажет подсказку.
    """
    try:
        png_bytes = fig.to_image(
            format="png",
            width=width,
            height=height,
            scale=scale,
        )
    except Exception:
        st.caption(
            "📷 Для экспорта графиков в PNG установите `kaleido`: "
            "`pip install kaleido`"
        )
        return

    st.download_button(
        "📷 PNG",
        data=png_bytes,
        file_name=export_filename(filename_base, "png"),
        mime="image/png",
        key=key_suffix,
        width='stretch',
    )


def safe_filename(s: str) -> str:
    """
    Превращает строку в безопасное имя файла:
    убирает запрещённые символы, оставляет буквы/цифры/дефис/подчёркивание.
    """
    if not s:
        return "file"
    # Запрещённые в Windows: \ / : * ? " < > |
    bad = '\\/:*?"<>|'
    out = "".join(ch if ch not in bad else "_" for ch in str(s))
    out = out.strip().rstrip(".")
    return out or "file"