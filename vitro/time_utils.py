# vitro/time_utils.py
"""
Утилиты для работы со временем.

Все timestamp в БД (log.timestamp, users_activity.timestamp) хранятся
в МСК (Europe/Moscow) — их пишут `msk_now_str()` / `now_msk()`,
поэтому результат не зависит от часового пояса сервера.
При показе пользователю дополнительный сдвиг не нужен.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

# МСК = UTC+3 круглый год (летнее время отменено в 2014).
MSK = ZoneInfo("Europe/Moscow")

# Имя зоны для `st.column_config.DatetimeColumn(timezone=...)`.
MSK_TZ_NAME = "Europe/Moscow"

# Единый формат дат в таблицах приложения (как в «Авторах / Все замечания»):
#   TABLE_DISPLAY_FMT — для DatetimeColumn(format=...);
#   TABLE_PY_FMT      — тот же формат через strftime.
TABLE_DISPLAY_FMT = "DD.MM.YYYY HH:mm"
TABLE_PY_FMT = "%d.%m.%Y %H:%M"


def now_msk() -> datetime:
    """Текущее время в МСК независимо от часового пояса сервера."""
    return datetime.now(MSK)


def msk_now_str() -> str:
    """Время МСК в формате БД: 'YYYY-MM-DDTHH:MM:SS' (без offset)."""
    return now_msk().strftime("%Y-%m-%dT%H:%M:%S")


def parse_utc(timestamp_str) -> datetime | None:
    """
    Парсит строку из БД формата 'YYYY-MM-DDTHH:MM:SS' → datetime (UTC).
    Возвращает None, если строка пустая или не парсится.
    """
    if not timestamp_str:
        return None
    try:
        return datetime.strptime(str(timestamp_str)[:19], "%Y-%m-%dT%H:%M:%S")
    except (ValueError, TypeError):
        return None


def to_msk(dt: datetime | None) -> datetime | None:
    """Приводит datetime к МСК. Naive считается уже московским."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=MSK)
    return dt.astimezone(MSK)


def parse_msk(timestamp_str) -> datetime | None:
    """Парсит строку из БД как время МСК (в этом формате его пишет msk_now_str)."""
    if not timestamp_str:
        return None
    try:
        return datetime.strptime(
            str(timestamp_str)[:19], "%Y-%m-%dT%H:%M:%S"
        ).replace(tzinfo=MSK)
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
#  Даты из БД для таблиц (st.column_config.DatetimeColumn)
# ---------------------------------------------------------------------------
def _text_series(series) -> pd.Series:
    """Любой вход (Series / список / скаляр) → строковый ряд (пустое → NA)."""
    if isinstance(series, pd.Series):
        return series.astype("string")
    return pd.Series(series, dtype="string")


def utc_db_series_to_msk(series):
    """UTC-строки из БД (`2026-10-15T14:43:15Z` и без `Z`) → datetime64[МСК].

    Это даты `comments.created` / `comments.fix_date`: в БД они в UTC.
    Пустое или нераспознанное значение → NaT (таблица не падает).
    Пересчёт идёт по базе часовых поясов IANA, поэтому переход через
    полночь не даёт сдвига на сутки.
    """
    dt = pd.to_datetime(_text_series(series), utc=True,
                        format="ISO8601", errors="coerce")
    return dt.dt.tz_convert(MSK)


def msk_db_series_to_msk(series):
    """Уже-МСК строки из БД (`2026-12-10T12:05:00` / `2026-12-10 12:05:00`)
    → datetime64[МСК] БЕЗ сдвига.

    Это даты, которые пишет `msk_now_str()`: `comments.category_date`,
    журнал `log.timestamp`. В строке нет зоны — значит, время уже
    московское; повторный перевод на +3 уехал бы на 3 часа.
    Финальный `Z` (если он всё-таки встретится) отсекается: значение
    остаётся «как записано», сдвига нет.
    Пустое или нераспознанное значение → NaT.
    """
    text = _text_series(series)
    cleaned = (text.str.strip()
                   .str.rstrip("Zz")
                   .str.replace(" ", "T", regex=False))
    dt = pd.to_datetime(cleaned, format="ISO8601", errors="coerce")
    try:
        return dt.dt.tz_localize(MSK)
    except (TypeError, AttributeError):
        # В данных попался явный offset — честно пересчитываем в МСК.
        return dt.dt.tz_convert(MSK)


def db_to_msk(series, already_msk: bool = False):
    """Дата из БД → datetime64[Europe/Moscow] для `DatetimeColumn`.

    already_msk=False (по умолчанию) — колонка в UTC (`created`, `fix_date`);
    already_msk=True — колонка уже в МСК (`category_date`, `log.timestamp`).
    """
    if already_msk:
        return msk_db_series_to_msk(series)
    return utc_db_series_to_msk(series)


def db_to_msk_text(series, already_msk: bool = False) -> pd.Series:
    """Дата из БД → строка «ДД.ММ.ГГГГ ЧЧ:ММ» в МСК (пусто → «»).

    Для таблиц, чей срез уходит в Excel/PDF-выгрузку: тип колонки не меняем
    (остаётся текстом, чтобы не сломать файл), но время и формат — как
    в «Авторах / Все замечания». ISO-строк с `T`/`Z` на экране не остаётся.
    """
    msk = db_to_msk(series, already_msk=already_msk)
    return msk.dt.strftime(TABLE_PY_FMT).fillna("")


def fmt_msk(timestamp_str, with_msk_label: bool = False) -> str:
    """
    Парсит timestamp из БД (UTC) и возвращает строку в МСК.

    Аргументы:
      timestamp_str    — строка из БД.
      with_msk_label   — если True, добавляет «(МСК)» в конец.
                         Используется в хедерах (app.py, deadlines.py).

    Возвращает:
      - '—', если timestamp пустой.
      - Исходную строку, если парсинг не удался.
      - Строку в МСК иначе.
    """
    if not timestamp_str:
        return "—"

    dt = parse_msk(timestamp_str)
    if dt is None:
        return str(timestamp_str)

    base = dt.strftime("%d.%m.%Y, %H:%M")

    if with_msk_label:
        return f"{base} (МСК)"
    return base
