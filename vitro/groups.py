# vitro/groups.py
"""
«№ группы замечаний» — номер группы из Витрокад, БЕЗ составного ключа.

Требование владельца
--------------------
«Выделять и сортировать № групп замечаний; каждое замечание имеет ID
и № группы — это два разных идентификатора».

Что это значит для кода
-----------------------
В Витро у замечания есть:
  * `VitroBaseLibraryItemGroupNum` — Edm.Double, номер группы (может быть null);
  * `VitroBaseLibraryItemGroupId`  — GUID группы строкой.

Показываем и фильтруем именно НОМЕР группы, как он пришёл из Витро:
    1.0  → «1»        1.5 → «1.5»        12.0 → «12»
    null → «— Без группы —» (UNKNOWN_GROUP)

Составного ключа вида `<марка>-<номер>` («АС2-1») в этом модуле больше НЕТ:
владелец его не просил, а одинаковый номер в разных комплектах — это одна
и та же группа (решение владельца). `marka_from_complex` оставлена как
утилита на будущее, но из фильтра и колонок она не используется.

Модуль не зависит от Streamlit на уровне импорта: UI-модуль фильтров
подтягивается лениво (первый вызов `marka_from_complex`), чтобы
`vitro.groups` можно было импортировать из скриптов проверки.
"""

from __future__ import annotations

import pandas as pd

# Значение «группы нет» для мультиселекта в UI и для подписи пустого номера.
UNKNOWN_GROUP = "— Без группы —"

# Имена колонок БД (см. vitro/sqlite_db.py).
GROUP_NUM_COL = "vitro_group_num"
GROUP_ID_COL = "vitro_group_id"

# Колонка-номер в таблицах UI (Все замечания, Поиск). Числовая (float + NaN),
# чтобы сортировка по клику шла как по числу, а не как по тексту.
GROUP_TABLE_COL = "№ группы"

# Фоны ВСЕХ таблиц приложения (см. `zebra_style`) — единственное место,
# где заданы цвета зебры. Вкладки свои оттенки не хардкодят: они зовут
# `zebra_style` / `zebra_only`, а цвета берутся отсюда.
#
# Владелец: «сделай ненавязчивую зебру чтобы строчки не рябили» — поэтому
# оба оттенка очень светлые, насыщенных цветов нет. Подсветка группы стала
# одним спокойным тоном вместо палитры по номеру группы: группа читается,
# но не «кричит».
#
# Контраст (светлая тема Streamlit: текст таблицы #31333F, секции [theme]
# в .streamlit/config.toml нет):
#   * #31333F на зебре #F6F8FA          — ≈12:1;
#   * #31333F на подсветке #E4EEF9      — ≈11:1;
#   * норма WCAG AA для основного текста — 4.5:1, запас больше чем двойной.
#   * зебра и подсветка группы различаются между собой в ≈1.1:1 — этого
#     хватает, чтобы группа читалась, но полосатость не «рябит».
ZEBRA_BG = "#F6F8FA"   # чётные строки: очень светлый серо-голубой
GROUP_BG = "#E4EEF9"   # строки повторяющихся групп: спокойный голубой

# Зебра в РЕДАКТОРАХ (`st.data_editor`: Сводный план, «Ждут заказчика»,
# разметка категорий). Один выключатель на все три таблицы: `False` —
# редакторы снова получают «голый» DataFrame без полосок (откат в одну
# строку, без правки вкладок).
#
# Ограничение Streamlit 1.64 (осознанно принято владельцем): стили
# pandas.Styler в st.data_editor применяются ТОЛЬКО к НЕредактируемым
# колонкам (`.venv/Lib/site-packages/streamlit/elements/widgets/
# data_editor.py`, докстринг st.data_editor: «Styles from pandas.Styler
# will only be applied to non-editable columns»). Поэтому на единственной
# редактируемой колонке полоски обрываются — «шов»: колонка остаётся
# с ровным фоном. Данные, column_config, disabled и возврат правок от
# этого не меняются (проверено AppTest — см.
# `scripts/check_zebra_editors.py`).
ZEBRA_IN_EDITORS = True

_UI_FILTERS = None   # ленивая ссылка на vitro.ui._filters


def _ui_filters():
    """Модуль общих фильтров (ленивый импорт — Streamlit тянется один раз)."""
    global _UI_FILTERS
    if _UI_FILTERS is None:
        from vitro.ui import _filters as mod
        _UI_FILTERS = mod
    return _UI_FILTERS


# ---------------------------------------------------------------------------
#  Марка комплекта (утилита на будущее, в фильтре не участвует)
# ---------------------------------------------------------------------------
def marka_from_complex(complex_code) -> str:
    """2-й блок шифра комплекта в верхнем регистре.

    «АТ-РД-АС2-С-00» → «АС2»; пустой/мусорный шифр → "".

    Логика не дублируется: вызывается `_extract_2nd_block` из
    `vitro/ui/_filters.py`. Любой сбой (в т.ч. отсутствие Streamlit)
    не должен ронять вкладку — возвращаем пустую строку.
    """
    try:
        return _ui_filters()._extract_2nd_block(complex_code) or ""
    except Exception:  # noqa: BLE001 — мусорный шифр не должен падать
        return ""


# ---------------------------------------------------------------------------
#  Номер группы: число ↔ подпись
# ---------------------------------------------------------------------------
def group_number(value) -> float | None:
    """Номер группы как число: 1.0 → 1.0, «1.5» → 1.5, None/NaN/мусор → None."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", ".")
        if not text:
            return None
        value = text
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:          # NaN
        return None
    return num


def _num_text(value) -> str:
    """Номер группы → строка без хвоста «.0»: 1.0 → «1», 1.5 → «1.5»."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ""
        num = group_number(text)
        if num is None:
            return text          # не число — отдаём как есть (например UNKNOWN_GROUP)
        value = num
    num = group_number(value)
    if num is None:
        return ""
    if num.is_integer():
        return str(int(num))
    return f"{num:g}"


def group_label(value) -> str:
    """Человекочитаемая подпись номера группы.

    `group_label(1)`   → «1»
    `group_label(12.0)`→ «12»
    `group_label(1.5)` → «1.5»
    `group_label(None)`→ «— Без группы —»
    Строка (например само `UNKNOWN_GROUP`) возвращается без изменений —
    так эту функцию можно передавать в `format_func` мультиселекта.
    """
    text = _num_text(value)
    return text or UNKNOWN_GROUP


# ---------------------------------------------------------------------------
#  Работа с DataFrame
# ---------------------------------------------------------------------------
def _numbers(df: pd.DataFrame, nums: dict | None = None,
             num_col: str = GROUP_NUM_COL,
             id_col: str = "id") -> pd.Series:
    """Числовой ряд номеров групп для переданного среза (float, NaN — нет группы).

    Откуда номер:
      1) готовая колонка `№ группы` (срез уже прошёл через add_group_num);
      2) колонка `vitro_group_num` в самом срезе (результаты Поиска);
      3) словарь `nums` {id замечания: номер} — когда срез пришёл из общего
         загрузчика `_load_all_categorized` без этих полей;
      4) иначе — группы нет (NaN, до синхронизации).
    """
    if df is None or df.empty:
        return pd.Series([], dtype="float64")

    if GROUP_TABLE_COL in df.columns:
        raw = df[GROUP_TABLE_COL]
    elif num_col in df.columns:
        raw = df[num_col]
    elif nums is not None and id_col in df.columns:
        raw = df[id_col].map(nums)
    else:
        raw = pd.Series([None] * len(df), index=df.index)

    return pd.to_numeric(raw, errors="coerce").astype("float64")


def add_group_num(df: pd.DataFrame, nums: dict | None = None,
                  num_col: str = GROUP_NUM_COL,
                  id_col: str = "id") -> pd.DataFrame:
    """Возвращает копию среза с числовой колонкой `№ группы` (float + NaN)."""
    if df is None:
        return df
    out = df.copy()
    out[GROUP_TABLE_COL] = _numbers(out, nums=nums, num_col=num_col,
                                    id_col=id_col)
    return out


def group_options(df: pd.DataFrame, nums: dict | None = None,
                  num_col: str = GROUP_NUM_COL,
                  id_col: str = "id") -> list:
    """Варианты мультиселекта: реальные номера групп среза + «Без группы».

    Номера — числа (1.0, 1.5, …), подпись даёт `group_label`.
    «— Без группы —» попадает в конец, только если в срезе действительно
    есть замечания без группы.
    """
    numbers = _numbers(df, nums=nums, num_col=num_col, id_col=id_col)
    known = sorted({float(v) for v in numbers.dropna().tolist()})
    if bool(numbers.isna().any()):
        known.append(UNKNOWN_GROUP)
    return known


def filter_by_group(df: pd.DataFrame, selected=(),
                    nums: dict | None = None,
                    num_col: str = GROUP_NUM_COL,
                    id_col: str = "id") -> pd.DataFrame:
    """Оставляет ВСЕ строки выбранных номеров групп.

    Пустой выбор → срез без изменений. `UNKNOWN_GROUP` в выборе добавляет
    замечания без группы. Одинаковый номер в разных комплектах — одна
    группа (решение владельца), поэтому по комплекту ничего не разделяем.
    """
    if df is None or df.empty or not selected:
        return df

    wanted_nums = {n for n in (group_number(v) for v in selected)
                   if n is not None}
    want_unknown = any(isinstance(v, str) and v.strip() == UNKNOWN_GROUP
                       for v in selected)
    if not wanted_nums and not want_unknown:
        return df

    numbers = _numbers(df, nums=nums, num_col=num_col, id_col=id_col)
    mask = numbers.isin(wanted_nums)
    if want_unknown:
        mask = mask | numbers.isna()
    return df[mask]


def sort_by_group(df: pd.DataFrame, col: str = GROUP_TABLE_COL) -> pd.DataFrame:
    """Стабильная сортировка по номеру группы: пустые — в конец."""
    if df is None or df.empty or col not in df.columns:
        return df
    return df.sort_values(col, kind="stable", na_position="last")


def _repeated_numbers(df: pd.DataFrame, col: str) -> set:
    """Номера групп, которые встречаются в срезе больше одного раза."""
    if df is None or df.empty or col not in df.columns:
        return set()
    numbers = pd.to_numeric(df[col], errors="coerce")
    counts = numbers.dropna().value_counts()
    return {float(v) for v in counts[counts > 1].index}


def row_backgrounds(df: pd.DataFrame, col: str | None = GROUP_TABLE_COL,
                    zebra_bg: str = ZEBRA_BG,
                    group_bg: str = GROUP_BG) -> list:
    """CSS-фон каждой строки среза — по порядку строк (позиция, не индекс).

    Сначала зебра: позиции 0, 2, 4… получают `zebra_bg`, нечётные —
    пустую строку (фон Streamlit остаётся как есть). Поверх зебры —
    подсветка группы: строка, чей № группы повторяется в срезе, всегда
    получает один и тот же `group_bg`, поэтому зебра её не перебивает
    и цвет группы одинаков у всех её строк.

    `col=None` — только зебра, без подсветки групп (таблицы, в которых
    номера групп нет или он не нужен).

    Пустой срез → пустой список (не падает).
    """
    backgrounds = [zebra_bg if pos % 2 == 0 else ""
                   for pos in range(len(df) if df is not None else 0)]
    if col is None or df is None:
        return backgrounds
    repeated = _repeated_numbers(df, col)
    if not repeated or not backgrounds:
        return backgrounds

    numbers = pd.to_numeric(df[col], errors="coerce")
    for pos, value in enumerate(numbers.tolist()):
        num = group_number(value)
        if num is not None and num in repeated:
            backgrounds[pos] = group_bg
    return backgrounds


def _styler_cell_limit() -> int:
    """Сколько ячеек pandas готов стилизовать (лимит `styler.render`).

    `st.dataframe` вызывает `marshall_styler`, а тот падает с
    `StreamlitAPIException`, если ячеек больше этого лимита. Проверяем
    заранее, чтобы вкладка не уронилась из-за зебры.
    """
    try:
        return int(pd.options.styler.render.max_elements)
    except Exception:  # noqa: BLE001 — чужой конфиг не должен ронять таблицу
        return 262144


def zebra_style(df: pd.DataFrame, col: str | None = GROUP_TABLE_COL,
                zebra_bg: str = ZEBRA_BG, group_bg: str = GROUP_BG,
                group_highlight: bool = True,
                skip_cols=(), base=None):
    """Ненавязчивая зебра строк + (по желанию) приглушённая подсветка групп.

    Одна функция на ВСЕ таблицы приложения (`st.dataframe`); цвета живут
    только здесь.

    Что рисует (фон ставится на ВСЕ ячейки строки одинаково, чтобы не было
    «пятен» от соседних стилей):
      * чётные строки (позиции 0, 2, 4…) — очень светлый серо-голубой
        `zebra_bg` (#F6F8FA), нечётные — без заливки;
      * если `group_highlight=True` и в срезе есть колонка «№ группы»:
        строки, чей номер группы повторяется, получают `group_bg` (#E4EEF9)
        поверх зебры — цвет группы одинаков у всех её строк и не зависит
        от позиции строки.

    Режимы:
      * `groups.zebra_only(df)` — только зебра, без подсветки групп
        (Сводка, Сроки, План, Категории, Экспорт, СО/ВОР, Управление);
      * `zebra_style(df)` — зебра + подсветка групп (Авторы, Поиск);
      * `group_highlight=False` — то же, что `zebra_only`;
      * `skip_cols=("Статус",)` — колонки, которые красит СВОЙ стиль
        вызывающей вкладки (например палитра статусов в журнале
        «Управления»): их зебра не трогает;
      * `base=<Styler>` — дописать зебру к уже существующему Styler
        (сначала зебра, потом свои цвета: в CSS побеждает последнее
        объявление, поэтому цвета вкладки остаются видны).

    Возвращает `pandas.Styler` для любого непустого среза; пустой срез
    (и `None`) возвращается как есть — Styler на пустой таблице не нужен.
    Одна строка, таблица без колонки «№ группы», срез без групп и
    повторяющийся индекс не падают. Если ячеек больше лимита pandas
    (`styler.render.max_elements`, по умолчанию 262 144) — возвращаем срез
    БЕЗ стиля: лучше таблица без полосок, чем упавшая вкладка.

    Только фон, никакого форматирования значений: форматирование остаётся
    за `column_config` (для `st.dataframe` Styler нужен именно для цвета —
    см. документацию Streamlit 1.64), поэтому `LinkColumn` «Витро»,
    `NumberColumn` «№ группы» и `DatetimeColumn` «Создано» продолжают
    работать.

    `st.data_editor` напрямую не обслуживается: Streamlit 1.64 применяет
    стили Styler только к НЕредактируемым колонкам, поэтому в редакторах
    полоски обрываются на редактируемой колонке — для них есть отдельная
    обёртка `zebra_editor` (флаг `ZEBRA_IN_EDITORS`), которая зовёт эту же
    функцию и не дублирует цвета.
    """
    if df is None or df.empty:
        return df

    # `Styler.apply` не работает с неуникальным индексом (KeyError),
    # а срез после фильтров может прийти с повторами. Индекс в таблицах
    # скрыт (`hide_index=True`), поэтому сбрасываем его только при повторах.
    # С готовым `base` индекс трогать нельзя — он должен совпадать со Styler.
    if base is not None:
        if not df.index.is_unique:
            return base          # не рискуем: оставляем только цвета вкладки
        frame = df
    else:
        frame = df if df.index.is_unique else df.reset_index(drop=True)

    cols = [c for c in frame.columns if c not in skip_cols]
    if not cols:
        return base if base is not None else frame

    # Лимит pandas: выше него `st.dataframe` упадёт на marshall_styler.
    if int(frame.size) > _styler_cell_limit():
        return base if base is not None else frame

    backgrounds = row_backgrounds(
        frame,
        col=col if group_highlight else None,
        zebra_bg=zebra_bg, group_bg=group_bg,
    )
    css_frame = pd.DataFrame(
        [[f"background-color: {css}" if css else ""] * len(cols)
         for css in backgrounds],
        index=frame.index, columns=cols,
    )

    def _apply(_frame) -> pd.DataFrame:
        return css_frame

    target = base if base is not None else frame.style
    return target.apply(_apply, axis=None, subset=cols)


def zebra_only(df: pd.DataFrame, **kwargs):
    """Ненавязчивая зебра без подсветки групп.

    Короткий режим `zebra_style` для таблиц, где номеров групп нет:
    Сводка, Сроки, План выдачи, Категории, Экспорт, СО/ВОР, Управление.
    Цвета — те же, из этого модуля (`ZEBRA_BG`).
    """
    kwargs.setdefault("group_highlight", False)
    return zebra_style(df, **kwargs)


def zebra_editor(df: pd.DataFrame, **kwargs):
    """Зебра для РЕДАКТОРОВ (`st.data_editor`) — через ту же `zebra_only`.

    Три редактора приложения (Сводный план готовности в «Плане выдачи»,
    «Ждут заказчика — Список» в «Авторах», разметка категорий) передают
    эту функцию вместо «голого» DataFrame. Цвета берутся только здесь,
    из `ZEBRA_BG`/`GROUP_BG`, — во вкладках своих оттенков нет.

    Ограничение Streamlit (принято владельцем): стили Styler в
    `st.data_editor` видны только на НЕредактируемых колонках, поэтому
    на редактируемой колонке полоски обрываются — остаётся ровный фон
    («шов»). Возврат правок от этого не страдает: `st.data_editor`
    возвращает обычный DataFrame с изменёнными значениями в любом случае.

    Выключатель — `ZEBRA_IN_EDITORS` (одна строка): `False` → редакторы
    получают исходный DataFrame и вкладки выглядят ровно, как раньше.

    Срез возвращается как есть (без Styler), если он пуст, больше лимита
    ячеек pandas или у него неуникальный индекс — тогда таблица просто
    без полосок, но не падает.
    """
    if df is None or not ZEBRA_IN_EDITORS:
        return df
    return zebra_only(df, **kwargs)


def highlight_groups(df: pd.DataFrame, col: str = GROUP_TABLE_COL):
    """Прежнее имя подсветки групп — теперь это `zebra_style`.

    Имя и первые два аргумента оставлены рабочими, чтобы не переписывать
    вызовы: подсветка групп больше не отдельная операция, а часть зебры
    (владелец просил одну ненавязчивую разметку, а не палитру по номерам
    групп). Палитры по номерам группы больше нет — если владелец попросит
    разные цвета, вернём отдельным параметром.
    """
    return zebra_style(df, col=col)
