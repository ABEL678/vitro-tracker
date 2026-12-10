# vitro/sqlite_db.py
"""
Работа с локальной SQLite-базой.
Ключевые особенности:
  - Оптимистичная блокировка категорий (category_version) для безопасного
    одновременного редактирования 10 специалистами.
  - Функция load_remarks_for_editor для загрузки ограниченного среза
    замечаний в st.data_editor (не тянем все 65k строк).
  - save_all атомарно перезаписывает documents/comments, сохраняя
    ранее введённые категории и их версии по ID замечания.
"""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv

from vitro.sheets import unique_vitro_sheets
from vitro.time_utils import msk_now_str

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DB_PATH = os.environ.get("SQLITE_PATH", "data/vitro.db")
DB_FULL_PATH = ROOT / DB_PATH
DB_FULL_PATH.parent.mkdir(parents=True, exist_ok=True)
# TEMP системы может быть недоступен питону (EDR/controlled folder access):
# перенаправляем временные файлы sqlite в каталог проекта.
_TMP_DIR = ROOT / "data" / "_tmp"
_TMP_DIR.mkdir(parents=True, exist_ok=True)
os.environ["TEMP"] = str(_TMP_DIR)
os.environ["TMP"] = str(_TMP_DIR)


# ---------------------------------------------------------------------------
#  Подключение
# ---------------------------------------------------------------------------
@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_FULL_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA foreign_keys = ON")
    # Единый фильтр исключённых листов (v1.5): SQL-функции для запросов,
    # идущих мимо загрузчиков (см. vitro/exclusions.py). Регистрируются
    # на каждом соединении; при пустых правилах SQL-условия = «1=1»,
    # поэтому накладных расходов нет.
    from vitro.exclusions import register_sql_functions
    register_sql_functions(conn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------------
#  Инициализация схемы
# ---------------------------------------------------------------------------
def init_db() -> None:
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents (
            id             INTEGER PRIMARY KEY,
            leaf           TEXT NOT NULL,
            discipline     TEXT,
            section        TEXT,
            complex        TEXT,
            status         TEXT,
            revision       TEXT,
            dir_ref        TEXT,
            name           TEXT,
            status_date    TEXT,
            sheet_number   TEXT,
            vitro_guid     TEXT,
            vitro_version  INTEGER,
            send_date      TEXT,
            workflow_id    INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_documents_complex    ON documents(complex);
        CREATE INDEX IF NOT EXISTS idx_documents_discipline ON documents(discipline);

        CREATE TABLE IF NOT EXISTS comments (
            id                     INTEGER PRIMARY KEY,
            doc_id                 INTEGER NOT NULL,
            comment                TEXT,
            status                 TEXT,
            author                 TEXT,
            created                TEXT,
            fix_date               TEXT,
            category               TEXT,
            category_date          TEXT,
            category_user          TEXT,
            category_version       INTEGER DEFAULT 0,
            category_updated_at    TEXT,
            vitro_group_num        REAL,
            vitro_group_id         TEXT,
            FOREIGN KEY (doc_id) REFERENCES documents(id)
        );
        CREATE INDEX IF NOT EXISTS idx_comments_doc      ON comments(doc_id);
        CREATE INDEX IF NOT EXISTS idx_comments_status   ON comments(status);
        CREATE INDEX IF NOT EXISTS idx_comments_category ON comments(category);

        CREATE TABLE IF NOT EXISTS history_status (
            snapshot_date TEXT NOT NULL,
            comment_id    INTEGER NOT NULL,
            status        TEXT,
            complex       TEXT,
            PRIMARY KEY (snapshot_date, comment_id)
        );
        CREATE INDEX IF NOT EXISTS idx_history_status_complex ON history_status(complex);

        CREATE TABLE IF NOT EXISTS history_summary (
            snapshot_date TEXT NOT NULL,
            complex       TEXT NOT NULL,
            total         INTEGER,
            closed        INTEGER,
            annulled      INTEGER,
            active        INTEGER,
            percent       REAL,
            PRIMARY KEY (snapshot_date, complex)
        );

        CREATE TABLE IF NOT EXISTS complexes (
            code        TEXT PRIMARY KEY,
            name        TEXT,
            discipline  TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_complexes_discipline ON complexes(discipline);

        CREATE TABLE IF NOT EXISTS log (
            timestamp TEXT,
            event     TEXT,
            message   TEXT,
            rows      INTEGER,
            status    TEXT
        );

        CREATE TABLE IF NOT EXISTS users_activity (
            timestamp  TEXT,
            user       TEXT,
            comment_id INTEGER,
            old_cat    TEXT,
            new_cat    TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_users_activity_user ON users_activity(user);

        -- Исключённые из трекинга листы (настройка UI, v1.5).
        -- kind = 'sheet'       — номер листа («ЗД.01») или полный шифр
        --                        листа («АТ-РД-ОВ2-С-00-ЗД.01»);
        -- kind = 'name_prefix' — начало названия листа («Задание на»).
        -- Хранится отдельно от documents/comments: исключение — только
        -- фильтрация на чтении, данные не удаляются.
        CREATE TABLE IF NOT EXISTS ui_exclusions (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            kind       TEXT NOT NULL,
            value      TEXT NOT NULL,
            created_at TEXT,
            created_by TEXT,
            UNIQUE(kind, value)
        );

        -- План выдачи комплектов (вкладка «План выдачи»)
        -- Ведомость основных комплектов: одна строка = один комплект.
        CREATE TABLE IF NOT EXISTS plan_kits (
            code         TEXT PRIMARY KEY,   -- шифр комплекта
            name         TEXT,               -- наименование
            discipline   TEXT,
            section      TEXT,
            plan_status  TEXT,               -- ручной статус из ведомости (опц.)
            due_date     TEXT,               -- срок готовности, ISO (редактируется в UI)
            due_comment  TEXT,               -- пояснение (опц.)
            updated_at   TEXT,
            updated_by   TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_plan_kits_disc ON plan_kits(discipline);

        -- Ведомости чертежей: одна строка = один лист (позиция).
        CREATE TABLE IF NOT EXISTS plan_drawings (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            kit_code     TEXT NOT NULL,      -- шифр комплекта (FK → plan_kits.code)
            sheet_no     TEXT,               -- номер листа («10.01», «СО»…)
            title        TEXT,               -- наименование чертежа
            discipline   TEXT,
            section      TEXT,
            qty          INTEGER DEFAULT 1,  -- количество чертежей (план)
            planned_date TEXT,               -- плановая дата выдачи, ISO (опц.)
            source       TEXT DEFAULT 'excel',
            source_file  TEXT,
            uploaded_at  TEXT,
            uploaded_by  TEXT,
            FOREIGN KEY (kit_code) REFERENCES plan_kits(code)
        );
        CREATE INDEX IF NOT EXISTS idx_plan_drawings_kit ON plan_drawings(kit_code);

        -- Витрина статусов СО/ВР (патч 22.21)
        -- Одна строка = один лист СО/ВР в одном комплекте.
        -- Ключ: (complex, sheet_number, doc_id).
        CREATE TABLE IF NOT EXISTS documents_sovr (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            complex        TEXT NOT NULL,      -- шифр комплекта
            sheet_number   TEXT NOT NULL,      -- 'СО' или 'ВР' (нормализованный)
            doc_id         INTEGER NOT NULL,   -- id из таблицы documents
            status         TEXT,               -- статус листа (A/B/C/…)
            send_date      TEXT,               -- дата отправки на согласование (МСК)
            status_date    TEXT,               -- дата получения статуса (МСК)
            workflow_id    INTEGER,            -- номер процесса
            revision       TEXT,               -- ревизия
            name           TEXT,               -- полное наименование
            vitro_guid     TEXT,               -- GUID документа в Витро
            updated_at     TEXT,               -- время последней загрузки
            updated_by     TEXT,
            UNIQUE(complex, sheet_number, doc_id)
        );
        CREATE INDEX IF NOT EXISTS idx_documents_sovr_complex ON documents_sovr(complex);
        CREATE INDEX IF NOT EXISTS idx_documents_sovr_sheet   ON documents_sovr(sheet_number);

        -- Таблица-каркас: перечень комплектов СО/ВОР из Excel (СВОК).
        -- Патч 22.24: одна строка = комплект; заполняется парсером СВОК.
        CREATE TABLE IF NOT EXISTS sheets_sovr_template (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            kit_code        TEXT NOT NULL,     -- шифр комплекта
            sheet_no        TEXT,              -- 'СО'/'ВР' (совместимость)
            title           TEXT,              -- наименование комплекта
            discipline      TEXT,              -- дисциплина (группа)
            section         TEXT,              -- раздел
            marka           TEXT,              -- марка комплекта
            location        TEXT,              -- «Здание, Сооружение, Корпус»
            vor_status      TEXT,              -- сырой текст колонки T
            vor_not_issued  INTEGER DEFAULT 0, -- 1 = «Не выдается»
            source          TEXT,              -- имя файла Excel
            created_at      TEXT,
            updated_at      TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_sheets_sovr_template_kit ON sheets_sovr_template(kit_code);
        """)

        # Мягкая миграция: если БД была создана старой версией — добавим колонки
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(comments)")}
        for col, ddl in [
            ("category_version",    "INTEGER DEFAULT 0"),
            ("category_updated_at", "TEXT"),
            # П1: «№ группы замечаний» из Витрокад (номер + GUID группы).
            ("vitro_group_num",     "REAL"),
            ("vitro_group_id",      "TEXT"),
        ]:
            if col not in cols:
                conn.execute(f"ALTER TABLE comments ADD COLUMN {col} {ddl}")

        # Мягкая миграция для documents — новые поля для ссылок на Витро
        doc_cols = {r["name"] for r in conn.execute("PRAGMA table_info(documents)")}
        for col, ddl in [
            ("vitro_guid",    "TEXT"),
            ("vitro_version", "INTEGER"),
            ("send_date",     "TEXT"),      # патч 22.24: дата выдачи
            ("workflow_id",   "INTEGER"),   # патч 22.24: № процесса
        ]:
            if col not in doc_cols:
                conn.execute(f"ALTER TABLE documents ADD COLUMN {col} {ddl}")

        # Мягкая миграция sheets_sovr_template — поля перечня СВОК (22.24)
        tmp_cols = {r["name"] for r in conn.execute(
            "PRAGMA table_info(sheets_sovr_template)")}
        for col, ddl in [
            ("discipline",     "TEXT"),
            ("section",        "TEXT"),
            ("marka",          "TEXT"),
            ("location",       "TEXT"),   # 22.24b: «Здание, Сооружение, Корпус»
            ("vor_status",     "TEXT"),
            ("vor_not_issued", "INTEGER DEFAULT 0"),
        ]:
            if col not in tmp_cols:
                conn.execute(
                    f"ALTER TABLE sheets_sovr_template ADD COLUMN {col} {ddl}")

        # Мягкая миграция plan_drawings — колонка «номер листа»
        # (добавлена в v1.4.1 для реальных регистров «Комплекты чертежей»)
        dr_cols = {r["name"] for r in conn.execute("PRAGMA table_info(plan_drawings)")}
        if "sheet_no" not in dr_cols:
            conn.execute("ALTER TABLE plan_drawings ADD COLUMN sheet_no TEXT")

    # v1.5: старые правила исключений (sheet/name_prefix) заменяются
    # одним суффиксным правилом «ЗД». Идемпотентно; вызывается после
    # создания таблицы, отдельным соединением (вне текущей транзакции).
    from vitro.exclusions import migrate_legacy_rules
    migrate_legacy_rules()


# ---------------------------------------------------------------------------
#  Категоризация с оптимистичной блокировкой
# ---------------------------------------------------------------------------
def update_category_safe(comment_id: int, category: str, user: str,
                         expected_version: int) -> tuple[bool, str]:
    """
    Обновляет категорию только если версия в БД совпадает с ожидаемой.
    Возвращает (успех, сообщение).
    Записывает действие в users_activity.
    """
    now = msk_now_str()
    with get_conn() as conn:
        old_row = conn.execute(
            "SELECT category FROM comments WHERE id = ?", (comment_id,)
        ).fetchone()
        old_cat = old_row["category"] if old_row else None

        cur = conn.execute("""
            UPDATE comments
            SET category = ?, category_user = ?, category_date = ?,
                category_version = category_version + 1,
                category_updated_at = ?
            WHERE id = ? AND COALESCE(category_version, 0) = ?
        """, (category, user, now, now, comment_id, expected_version))

        if cur.rowcount == 0:
            row = conn.execute("""
                SELECT category, category_user, category_date
                FROM comments WHERE id = ?
            """, (comment_id,)).fetchone()
            if row:
                return False, (
                    f"Замечание уже изменил {row['category_user'] or 'другой пользователь'} "
                    f"({row['category_date'] or '—'}), новая категория: {row['category'] or '—'}"
                )
            return False, "Строка не найдена"

        conn.execute("""
            INSERT INTO users_activity (timestamp, user, comment_id, old_cat, new_cat)
            VALUES (?, ?, ?, ?, ?)
        """, (now, user, comment_id, old_cat, category))

    return True, "OK"


def update_category_force(comment_id: int, category: str,
                          user: str) -> tuple[bool, str]:
    """
    Принудительно обновляет категорию, игнорируя версию.
    Используется при импорте с флагом «Перезаписать».
    """
    now = msk_now_str()
    with get_conn() as conn:
        old_row = conn.execute(
            "SELECT category FROM comments WHERE id = ?", (comment_id,)
        ).fetchone()
        old_cat = old_row["category"] if old_row else None

        cur = conn.execute("""
            UPDATE comments
            SET category = ?, category_user = ?, category_date = ?,
                category_version = COALESCE(category_version, 0) + 1,
                category_updated_at = ?
            WHERE id = ?
        """, (category, user, now, now, comment_id))

        if cur.rowcount == 0:
            return False, "Строка не найдена"

        conn.execute("""
            INSERT INTO users_activity (timestamp, user, comment_id,
                                        old_cat, new_cat)
            VALUES (?, ?, ?, ?, ?)
        """, (now, user, comment_id, old_cat, category))

    return True, "OK"


# ---------------------------------------------------------------------------
#  Загрузка среза замечаний для st.data_editor
# ---------------------------------------------------------------------------
def load_remarks_for_editor(disciplines=None, kits=None, sections=None,
                            statuses=None, only_uncategorized=False,
                            show_waiting=False, limit: int = 500):
    """
    Возвращает срез замечаний для редактора.

    Параметры:
      disciplines, kits, sections — фильтры по иерархии.
      statuses — список статусов.
      only_uncategorized — только без категории.
      show_waiting — если False, статус «Выполнено» исключается.
      limit — максимум строк.

    НИКОГДА не возвращает: Закрыто, Аннулировано.
    """
    import pandas as pd

    from vitro import exclusions

    q = """
        SELECT c.id,
               d.discipline,
               d.section,
               d.complex,
               REPLACE(REPLACE(d.leaf, '.pdf', ''), '.PDF', '') AS sheet,
               d.name AS sheet_name,
               d.status AS doc_status,
               c.comment,
               c.status AS api_status,
               c.author,
               strftime('%d.%m.%Y', c.created) AS created,
               c.category,
               c.category_user,
               c.category_date,
               COALESCE(c.category_version, 0) AS category_version
        FROM comments c
        JOIN documents d ON c.doc_id = d.id
        WHERE 1=1
    """
    params: list = []

    # Единый фильтр исключённых листов (v1.5)
    q += f" AND {exclusions.sql_keep_doc('d')}"

    # Жёсткое ограничение: НИКОГДА не показываем Закрыто / Аннулировано
    q += " AND c.status NOT IN ('Закрыто', 'Аннулировано')"

    # Статусы: если show_waiting=False — исключаем «Выполнено»
    if show_waiting:
        allowed_statuses = [
            "Новое", "Принято в работу", "Не принято",
            "К обсуждению", "Выполнено",
        ]
    else:
        allowed_statuses = [
            "Новое", "Принято в работу", "Не принято", "К обсуждению",
        ]

    if statuses:
        effective = [s for s in statuses if s in allowed_statuses]
        if effective:
            q += f" AND c.status IN ({','.join('?' * len(effective))})"
            params += effective
        else:
            q += " AND 1=0"
    else:
        q += f" AND c.status IN ({','.join('?' * len(allowed_statuses))})"
        params += allowed_statuses

    if disciplines:
        q += f" AND d.discipline IN ({','.join('?' * len(disciplines))})"
        params += list(disciplines)
    if sections:
        q += f" AND d.section IN ({','.join('?' * len(sections))})"
        params += list(sections)
    if kits:
        q += f" AND d.complex IN ({','.join('?' * len(kits))})"
        params += list(kits)
    if only_uncategorized:
        q += " AND (c.category IS NULL OR c.category = '')"

    q += " ORDER BY d.complex, d.leaf, c.id LIMIT ?"
    params.append(limit)

    with get_conn() as conn:
        return pd.read_sql(q, conn, params=params)


# ---------------------------------------------------------------------------
#  Атомарная запись документов и замечаний
# ---------------------------------------------------------------------------
def _pick(d, *keys, default=None):
    for k in keys:
        v = d.get(k)
        if v is not None and v != "":
            return v
    return default


def save_all(docs: list[dict], comments: list[dict], doc_ids: set) -> tuple:
    """
    Атомарно перезаписывает documents и comments.
    Сохраняет ранее введённые категории и их версии по ID замечания.
    Порядок:
      1. Читаем существующие категории и версии.
      2. DELETE FROM comments (освобождаем FK).
      3. DELETE FROM documents.
      4. INSERT документов.
      5. INSERT комментариев с перенесёнными категориями.
    """
    with get_conn() as conn:
        existing = {}
        for row in conn.execute("""
            SELECT id, category, category_date, category_user,
                   category_version, category_updated_at
            FROM comments
        """):
            existing[row["id"]] = (
                row["category"], row["category_date"], row["category_user"],
                row["category_version"] or 0, row["category_updated_at"],
            )

        conn.execute("DELETE FROM comments")
        conn.execute("DELETE FROM documents")

        if docs:
            conn.executemany("""
                INSERT INTO documents
                    (id, leaf, discipline, section, complex, status,
                     revision, dir_ref, name, status_date, sheet_number,
                     vitro_guid, vitro_version, send_date, workflow_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, [
                (d["id"], d["leaf"], d.get("discipline"), d.get("section"),
                 d.get("complex"), d.get("status"), d.get("revision"),
                 d.get("dir_ref"), d.get("name"), d.get("status_date"),
                 d.get("sheet_number"),
                 d.get("vitro_guid"), d.get("vitro_version"),
                 d.get("send_date"), d.get("workflow_id"))
                for d in docs
            ])

        rows = []
        for c in comments:
            cid = _pick(c, "id", "Id")
            did = _pick(c, "doc_id", "VitroBaseLibraryItemId")
            if cid is None or did is None or did not in doc_ids:
                continue
            cat, cat_date, cat_user, cat_ver, cat_upd = existing.get(
                cid, (None, None, None, 0, None)
            )
            rows.append((
                cid, did,
                _pick(c, "comment", "VitroBaseCommentNote", default=""),
                _pick(c, "status", "VitroBaseCommentStatus", default=""),
                _pick(c, "author", "VitroBaseCommentAuthor", default=""),
                _pick(c, "created", "Created", default=""),
                _pick(c, "fix_date", "VitroBaseCommentFixDate", default=None),
                _pick(c, "vitro_group_num", "group_num",
                      "VitroBaseLibraryItemGroupNum", default=None),
                _pick(c, "vitro_group_id", "group_id",
                      "VitroBaseLibraryItemGroupId", default=None),
                cat, cat_date, cat_user, cat_ver, cat_upd,
            ))

        if rows:
            conn.executemany("""
                INSERT INTO comments
                    (id, doc_id, comment, status, author, created, fix_date,
                     vitro_group_num, vitro_group_id,
                     category, category_date, category_user,
                     category_version, category_updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, rows)

    return (len(docs), len(rows))


# ---------------------------------------------------------------------------
#  Комплекты
# ---------------------------------------------------------------------------
def save_complexes(rows: list[dict]) -> int:
    if not rows:
        return 0
    with get_conn() as conn:
        conn.execute("DELETE FROM complexes")
        conn.executemany(
            "INSERT INTO complexes (code, name, discipline) VALUES (?, ?, ?)",
            [(r["code"], r.get("name", ""), r.get("discipline", "")) for r in rows]
        )
    return len(rows)


# ---------------------------------------------------------------------------
#  История
# ---------------------------------------------------------------------------
def save_history_summary(snapshot_date: str, summary: list[dict]) -> int:
    if not summary:
        return 0
    with get_conn() as conn:
        conn.executemany("""
            INSERT OR REPLACE INTO history_summary
                (snapshot_date, complex, total, closed, annulled, active, percent)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, [
            (snapshot_date, s["Комплект"], s["Всего замечаний"],
             s["Закрыто"], s["Аннулировано"], s["Активные"], s["% выполнения"])
            for s in summary
        ])
    return len(summary)


def save_history_status(snapshot_date: str, comments: list[dict],
                        doc_by_id: dict) -> int:
    if not comments:
        return 0
    with get_conn() as conn:
        rows = []
        for c in comments:
            cid = _pick(c, "id", "Id")
            did = _pick(c, "doc_id", "VitroBaseLibraryItemId")
            if cid is None:
                continue
            doc = doc_by_id.get(did)
            rows.append((
                snapshot_date, cid,
                _pick(c, "status", "VitroBaseCommentStatus", default=""),
                doc["complex"] if doc else "",
            ))
        conn.executemany("""
            INSERT OR REPLACE INTO history_status
                (snapshot_date, comment_id, status, complex)
            VALUES (?, ?, ?, ?)
        """, rows)
    return len(rows)


# ---------------------------------------------------------------------------
#  Логи
# ---------------------------------------------------------------------------
def log_event(event: str, message: str = "", rows: int = 0, status: str = "OK") -> None:
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO log (timestamp, event, message, rows, status)
            VALUES (?, ?, ?, ?, ?)
        """, (msk_now_str(), event, message, rows, status))


# ---------------------------------------------------------------------------
#  Статистика и очистка
# ---------------------------------------------------------------------------
def db_stats() -> dict:
    with get_conn() as conn:
        # Уникальные листы — ЕДИНЫЙ СТАНДАРТ «Плана выдачи» (патч 14):
        # sheets.unique_vitro_sheets (дедуп ревизий по complex +
        # sheet_number, нормализация шифров, отсечение мусорных).
        # Раньше считали SQL-выражением sql_count_sheets — без
        # нормализации латинских двойников и без отсечения мусорных
        # шифров, поэтому «Листов РД» в Управлении расходилось
        # с «Планом выдачи».
        doc_rows = conn.execute(
            "SELECT id, complex, sheet_number, name FROM documents "
            "WHERE complex IS NOT NULL"
        ).fetchall()
        return {
            "documents":         conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
            # Уникальные листы (патчи 11/14): стандарт «Плана выдачи».
            "sheets":            len(unique_vitro_sheets(
                                    [dict(r) for r in doc_rows])),
            "comments":          conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0],
            "categorized":       conn.execute(
                                    "SELECT COUNT(*) FROM comments "
                                    "WHERE category IS NOT NULL AND category <> ''"
                                 ).fetchone()[0],
            "history_snapshots": conn.execute(
                                    "SELECT COUNT(DISTINCT snapshot_date) FROM history_summary"
                                 ).fetchone()[0],
            "complexes":         conn.execute("SELECT COUNT(*) FROM complexes").fetchone()[0],
        }


def clear_all() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM comments")
        conn.execute("DELETE FROM documents")
        conn.execute("DELETE FROM complexes")
        conn.execute("DELETE FROM history_status")
        conn.execute("DELETE FROM history_summary")
        conn.execute("DELETE FROM log")
        conn.execute("DELETE FROM users_activity")


# ===========================================================================
#  План выдачи комплектов (вкладка «План выдачи»)
# ===========================================================================
def upsert_plan_kits(rows: list[dict], user: str = "") -> int:
    """
    Добавляет/обновляет комплекты плана по шифру (INSERT OR REPLACE).
    Редактированные в UI сроки готовности (due_date) при повторной
    загрузке ведомости НЕ перезаписываются пустым значением:
    если в новой строке дата не заполнена — остаётся прежняя.
    Возвращает число обработанных строк.
    """
    if not rows:
        return 0
    now = msk_now_str()
    with get_conn() as conn:
        for r in rows:
            code = str(r.get("code") or "").strip()
            if not code:
                continue
            new_due = r.get("due_date") or None
            conn.execute("""
                INSERT INTO plan_kits
                    (code, name, discipline, section, plan_status,
                     due_date, due_comment, updated_at, updated_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    -- Пустая строка в ведомости НЕ затирает ранее
                    -- сохранённое значение (NULLIF '' → NULL → COALESCE):
                    name        = COALESCE(NULLIF(excluded.name, ''),
                                           plan_kits.name, ''),
                    discipline  = COALESCE(NULLIF(excluded.discipline, ''),
                                           plan_kits.discipline, ''),
                    section     = COALESCE(NULLIF(excluded.section, ''),
                                           plan_kits.section, ''),
                    plan_status = COALESCE(NULLIF(excluded.plan_status, ''),
                                           plan_kits.plan_status, ''),
                    due_date    = COALESCE(excluded.due_date,
                                           plan_kits.due_date),
                    due_comment = COALESCE(NULLIF(excluded.due_comment, ''),
                                           plan_kits.due_comment, ''),
                    updated_at  = excluded.updated_at,
                    updated_by  = excluded.updated_by
            """, (
                code,
                r.get("name") or "",
                r.get("discipline") or "",
                r.get("section") or "",
                r.get("plan_status") or "",
                new_due,
                r.get("due_comment") or "",
                now,
                user,
            ))
    return len(rows)


def replace_plan_drawings_for_kits(rows: list[dict], user: str = "") -> int:
    """
    Заменяет чертежи тех комплектов, которые присутствуют в загруженных
    строках (DELETE по затронутым шифрам + INSERT). Комплекты, которых
    нет в plan_kits, создаются минимальной записью (один шифр).
    Возвращает число вставленных строк.
    """
    if not rows:
        return 0
    now = msk_now_str()
    kit_codes = sorted({str(r["kit_code"]).strip() for r in rows
                        if r.get("kit_code")})
    if not kit_codes:
        return 0
    with get_conn() as conn:
        # Комплекты, отсутствующие в плане, добавим заглушками,
        # чтобы сработал внешний ключ и комплект был виден в общей таблице.
        for code in kit_codes:
            conn.execute("""
                INSERT OR IGNORE INTO plan_kits (code, updated_at, updated_by)
                VALUES (?, ?, ?)
            """, (code, now, user))
        ph = ",".join("?" * len(kit_codes))
        conn.execute(
            f"DELETE FROM plan_drawings WHERE kit_code IN ({ph})",
            tuple(kit_codes))
        conn.executemany("""
            INSERT INTO plan_drawings
                (kit_code, sheet_no, title, discipline, section, qty,
                 planned_date, source, source_file, uploaded_at, uploaded_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'excel', ?, ?, ?)
        """, [(
            str(r["kit_code"]).strip(),
            r.get("sheet_no") or "",
            r.get("title") or "",
            r.get("discipline") or "",
            r.get("section") or "",
            int(r.get("qty") or 1),
            r.get("planned_date"),
            r.get("source_file") or "",
            now,
            user,
        ) for r in rows])
    return len(rows)


def update_plan_due_dates(changes: dict[str, str], user: str = "") -> int:
    """
    Обновляет сроки готовности (due_date) комплектов плана.
    changes — {шифр: ISO-дата или None}. Возвращает число обновлённых строк.
    """
    if not changes:
        return 0
    now = msk_now_str()
    with get_conn() as conn:
        n = 0
        for code, iso in changes.items():
            cur = conn.execute("""
                UPDATE plan_kits
                SET due_date = ?, updated_at = ?, updated_by = ?
                WHERE code = ?
            """, (iso, now, user, code))
            n += cur.rowcount
    return n


def load_plan_kits():
    """Все комплекты плана (без кэша — данные меняются кнопками вкладки)."""
    import pandas as pd

    with get_conn() as conn:
        return pd.read_sql("""
            SELECT code, name, discipline, section, plan_status,
                   due_date, due_comment, updated_at, updated_by
            FROM plan_kits
            ORDER BY code
        """, conn)


def load_plan_drawings():
    """Все позиции чертежей плана (без кэша).

    Исключённые листы (v1.5) отфильтровываются здесь — единая точка
    для «Плана выдачи»: сводная таблица, детальный план и выгрузка
    Excel получают уже очищенный набор. Сами plan_drawings не
    изменяются.
    """
    import pandas as pd

    from vitro import exclusions

    with get_conn() as conn:
        df = pd.read_sql("""
            SELECT id, kit_code, sheet_no, title, discipline, section, qty,
                   planned_date, source, source_file,
                   uploaded_at, uploaded_by
            FROM plan_drawings
            ORDER BY kit_code, id
        """, conn)
    return exclusions.filter_plan_df(df)


def clear_plan() -> None:
    """Полностью очищает план выдачи (комплекты + чертежи)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM plan_drawings")
        conn.execute("DELETE FROM plan_kits")


# ===========================================================================
#  СО и ВР (патч 22.21; маппинг send_date/workflow_id — патч 22.24)
# ===========================================================================
def _sovr_latest_rows(docs: list) -> list:
    """«Последний по процессу» лист СО/ВР из строк documents.

    Правило 22.21: для каждой пары (complex, sheet_number) — MAX(status_date),
    при равенстве — MAX(id). Все поля (status, send_date, workflow_id,
    revision, name, vitro_guid, doc_id) берутся из ОДНОЙ строки-победителя
    (патч 22.24, блок B) — никакого смешивания полей разных ревизий.

    Вход — list[dict|sqlite3.Row] с ключами documents. Возвращает
    list[dict] с нормализованными sheet_number ('СО'/'ВР') и
    doc_id (id исходной строки). Чистая функция: БД не трогает.
    """
    from vitro.sheet_kind import normalize_sheet_number

    best: dict[tuple, dict] = {}
    for r in docs or []:
        row = dict(r)
        kind = normalize_sheet_number(row.get("sheet_number"))
        if kind not in ("СО", "ВР"):
            continue
        key = (row.get("complex") or "", kind)
        row["sheet_number"] = kind
        row["doc_id"] = row.get("id")
        winner = best.get(key)
        if winner is None:
            best[key] = row
            continue
        w_sd = winner.get("status_date") or ""
        r_sd = row.get("status_date") or ""
        if r_sd > w_sd or (r_sd == w_sd and (row.get("id") or 0) > (winner.get("id") or 0)):
            best[key] = row
    return list(best.values())


def load_sovr_statuses(user: str = "") -> int:
    """
    Загружает/обновляет витрину статусов СО/ВР из таблицы documents.

    Правило «последний по процессу» — _sovr_latest_rows: MAX(status_date),
    при равенстве MAX(id); send_date и workflow_id берутся из той же
    строки-победителя (патч 22.24).
    - sheet_number нормализуется через sheet_kind.normalize_sheet_number().
    - Идемпотентно: DELETE FROM documents_sovr + INSERT заново.

    Возвращает число вставленных строк.
    """
    # Гарантируем наличие колонок send_date/workflow_id (патч 22.24):
    # init_db идемпотентен и вызывается здесь, чтобы функция работала
    # и до первого старта приложения на «старой» базе.
    init_db()

    with get_conn() as conn:
        rows = conn.execute("""
            SELECT id, complex, sheet_number, status, status_date,
                   send_date, workflow_id, revision, name, vitro_guid
            FROM documents
            WHERE complex IS NOT NULL AND sheet_number IS NOT NULL
        """).fetchall()

    best_rows = _sovr_latest_rows(rows)
    if not best_rows:
        return 0

    now = msk_now_str()

    with get_conn() as conn:
        conn.execute("DELETE FROM documents_sovr")

        inserted = 0
        for row in best_rows:
            conn.execute("""
                INSERT INTO documents_sovr
                    (complex, sheet_number, doc_id, status, send_date,
                     status_date, workflow_id, revision, name, vitro_guid,
                     updated_at, updated_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                row["complex"],
                row["sheet_number"],
                row["doc_id"],
                row.get("status"),
                row.get("send_date"),
                row.get("status_date"),
                row.get("workflow_id"),
                row.get("revision"),
                row.get("name"),
                row.get("vitro_guid"),
                now,
                user,
            ))
            inserted += 1

    return inserted


def upsert_documents(docs: list[dict]) -> int:
    """Вставка/обновление документов БЕЗ удаления comments (патч 22.24).

    Полная перезапись (save_all) удаляет comments, поэтому для сервисной
    кнопки «Обновить статусы СО и ВОР из Витро» нужен точечный upsert:
    свежие поля документов (status, status_date, send_date, workflow_id,
    revision, name, ...) сохраняются в documents, замечания не трогаются.

    Возвращает число обработанных строк.
    """
    if not docs:
        return 0
    init_db()
    with get_conn() as conn:
        conn.executemany("""
            INSERT INTO documents
                (id, leaf, discipline, section, complex, status,
                 revision, dir_ref, name, status_date, sheet_number,
                 vitro_guid, vitro_version, send_date, workflow_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                leaf          = excluded.leaf,
                discipline    = excluded.discipline,
                section       = excluded.section,
                complex       = excluded.complex,
                status        = excluded.status,
                revision      = excluded.revision,
                dir_ref       = excluded.dir_ref,
                name          = excluded.name,
                status_date   = excluded.status_date,
                sheet_number  = excluded.sheet_number,
                vitro_guid    = excluded.vitro_guid,
                vitro_version = excluded.vitro_version,
                send_date     = excluded.send_date,
                workflow_id   = excluded.workflow_id
        """, [
            (d["id"], d["leaf"], d.get("discipline"), d.get("section"),
             d.get("complex"), d.get("status"), d.get("revision"),
             d.get("dir_ref"), d.get("name"), d.get("status_date"),
             d.get("sheet_number"),
             d.get("vitro_guid"), d.get("vitro_version"),
             d.get("send_date"), d.get("workflow_id"))
            for d in docs
        ])
    return len(docs)


def load_sovr_table():
    """Все строки витрины СО/ВР + дисциплина/раздел/лист из documents.

    LEFT JOIN нужен фильтрам «Дисциплина»/«Раздел» (патч 22.24, A1):
    в самой витрине эти поля не хранятся, источник — documents.doc_id.
    """
    import pandas as pd

    from vitro import exclusions

    with get_conn() as conn:
        df = pd.read_sql("""
            SELECT s.complex, s.sheet_number, s.doc_id, s.status,
                   s.send_date, s.status_date, s.workflow_id,
                   s.revision, s.name, s.vitro_guid,
                   s.updated_at, s.updated_by,
                   d.discipline AS discipline,
                   d.section    AS section,
                   d.leaf       AS leaf
            FROM documents_sovr s
            LEFT JOIN documents d ON d.id = s.doc_id
            ORDER BY s.complex, s.sheet_number, s.status_date DESC
        """, conn)
    # Исключённые листы (v1.5) не показываем и в витрине СО/ВР.
    return exclusions.filter_df(df, complex_col="complex",
                                sheet_col="sheet_number", name_col="name")


# ---------------------------------------------------------------------------
#  Перечень СВОК (патч 22.24, блок C)
# ---------------------------------------------------------------------------
_SOVR_TEMPLATE_COLS = (
    "kit_code", "title", "discipline", "section", "marka", "location",
    "vor_status", "vor_not_issued", "source", "created_at", "updated_at",
)


def replace_sovr_template(rows: list[dict], source: str = "") -> dict:
    """Полная синхронизация перечня СВОК с таблицей sheets_sovr_template.

    Повторная загрузка: обновляет существующие комплекты, добавляет новые
    и удаляет исчезнувшие (одинаково с полной перезаписью состава других
    перечней проекта). created_at сохраняется у комплектов, которые уже
    были в перечне; updated_at — общий для загрузки.

    Возвращает {"kits": N, "not_issued": K, "removed": R, "added": A}.
    """
    now = msk_now_str()

    # Нормализуем и дедуплицируем вход по kit_code (последняя строка побеждает)
    normalized: dict[str, dict] = {}
    for r in rows or []:
        code = str(r.get("kit_code") or "").strip()
        if not code:
            continue
        normalized[code] = {
            "kit_code": code,
            "title": r.get("title") or "",
            "discipline": r.get("discipline") or "",
            "section": r.get("section") or "",
            "marka": r.get("marka") or "",
            "location": r.get("location") or "",
            "vor_status": r.get("vor_status") or "",
            "vor_not_issued": 1 if r.get("vor_not_issued") else 0,
            "source": r.get("source") or source or "",
        }

    with get_conn() as conn:
        existing = {
            r["kit_code"]: (r["created_at"], r["title"], r["discipline"],
                            r["section"], r["marka"],
                            r["vor_status"], r["vor_not_issued"])
            for r in conn.execute(
                "SELECT kit_code, created_at, title, discipline, section, "
                "marka, vor_status, vor_not_issued "
                "FROM sheets_sovr_template")
        }
        removed = len(set(existing) - set(normalized))
        added = len(set(normalized) - set(existing))

        conn.execute("DELETE FROM sheets_sovr_template")
        for code, row in normalized.items():
            created_at = (existing.get(code) or (None,))[0] or now
            conn.execute("""
                INSERT INTO sheets_sovr_template
                    (kit_code, sheet_no, title, discipline, section, marka,
                     location, vor_status, vor_not_issued,
                     source, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                code, None, row["title"], row["discipline"], row["section"],
                row["marka"], row["location"], row["vor_status"],
                row["vor_not_issued"], row["source"], created_at, now,
            ))

        not_issued = sum(1 for r in normalized.values()
                         if r["vor_not_issued"])

    return {
        "kits": len(normalized),
        "not_issued": not_issued,
        "removed": removed,
        "added": added,
        "updated_at": now,
    }


def load_sovr_template():
    """Перечень СВОК из БД (DataFrame). Пустая таблица → пустой DataFrame
    с ожидаемыми колонками."""
    import pandas as pd

    with get_conn() as conn:
        df = pd.read_sql(
            "SELECT kit_code, title, discipline, section, marka, location, "
            "vor_status, vor_not_issued, source, created_at, updated_at "
            "FROM sheets_sovr_template ORDER BY kit_code", conn)
    if df.empty:
        df = pd.DataFrame(columns=list(_SOVR_TEMPLATE_COLS))
    return df


def sovr_template_meta() -> dict:
    """Количество комплектов и время последней загрузки перечня СВОК."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt, MAX(updated_at) AS upd "
            "FROM sheets_sovr_template").fetchone()
    return {"count": int(row["cnt"] or 0) if row else 0,
            "updated_at": (row["upd"] if row else None) or ""}
