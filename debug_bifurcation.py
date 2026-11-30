"""Бифуркация: сравнение SQL-результата с _load_ready_for_a()."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pandas as pd
from vitro.sqlite_db import get_conn

# ============================================================
# ШАГ 1: Эталонный SQL — получаем 204 комплекта
# ============================================================
print("=" * 60)
print("ШАГ 1: Эталонный SQL")
print("=" * 60)

with get_conn() as conn:
    # Получаем эталонные строки
    sql_etalon = """
        SELECT d.complex, d.discipline, UPPER(d.status) AS doc_status
        FROM documents d
        WHERE UPPER(d.status) IN ('B','C')
          AND EXISTS(SELECT 1 FROM comments c WHERE c.doc_id=d.id)
          AND NOT EXISTS(
              SELECT 1 FROM comments c
              WHERE c.doc_id=d.id
                AND c.status NOT IN ('Закрыто','Аннулировано')
          )
        GROUP BY d.complex, d.discipline, UPPER(d.status)
        ORDER BY d.discipline, d.complex
    """
    df_etalon = pd.read_sql(sql_etalon, conn)
    print(f"Эталонный SQL: {len(df_etalon)} строк")
    if not df_etalon.empty:
        print(f"Колонки: {list(df_etalon.columns)}")
        print(f"Уникальных complex: {df_etalon['complex'].nunique()}")
        print(f"NULL в complex: {df_etalon['complex'].isna().sum()}")
        print(f"NULL в discipline: {df_etalon['discipline'].isna().sum()}")
        print(f"\nПервые 10 строк:")
        print(df_etalon.head(10).to_string())
        print(f"\nУникальные doc_status: {df_etalon['doc_status'].value_counts().to_dict()}")
        print(f"Уникальные discipline (топ-10): {df_etalon['discipline'].value_counts().head(10).to_dict()}")

# ============================================================
# ШАГ 2: Фактический SQL из _load_ready_for_a
# ============================================================
print("\n" + "=" * 60)
print("ШАГ 2: Фактический SQL из _load_ready_for_a")
print("=" * 60)

with get_conn() as conn:
    sql_actual = """
        WITH kit_comments AS (
            SELECT
                d.complex, d.discipline,
                UPPER(d.status) AS doc_status,
                c.id AS comment_id,
                c.status AS comment_status,
                c.created
            FROM documents d
            JOIN comments c ON c.doc_id = d.id
            WHERE UPPER(d.status) IN ('B', 'C')
        ),
        kit_summary AS (
            SELECT
                complex, discipline, doc_status,
                COUNT(*) AS n_total,
                SUM(CASE WHEN comment_status IN ('Закрыто', 'Аннулировано') THEN 1 ELSE 0 END) AS n_closed,
                MAX(created) AS last_status_change
            FROM kit_comments
            GROUP BY complex, discipline, doc_status
        )
        SELECT complex, discipline, doc_status, n_total, n_closed, last_status_change
        FROM kit_summary
        WHERE n_total = n_closed AND n_total > 0
        ORDER BY discipline, complex
    """
    df_actual = pd.read_sql(sql_actual, conn)
    print(f"Фактический SQL: {len(df_actual)} строк")
    if not df_actual.empty:
        print(f"Колонки: {list(df_actual.columns)}")
        print(f"Первые 10 строк:")
        print(df_actual.head(10).to_string())
    else:
        print("РЕЗУЛЬТАТ ПУСТОЙ!")
        
        # Проверим без WHERE n_total = n_closed
        sql_no_where = """
            WITH kit_comments AS (
                SELECT
                    d.complex, d.discipline,
                    UPPER(d.status) AS doc_status,
                    c.id AS comment_id,
                    c.status AS comment_status,
                    c.created
                FROM documents d
                JOIN comments c ON c.doc_id = d.id
                WHERE UPPER(d.status) IN ('B', 'C')
            ),
            kit_summary AS (
                SELECT
                    complex, discipline, doc_status,
                    COUNT(*) AS n_total,
                    SUM(CASE WHEN comment_status IN ('Закрыто', 'Аннулировано') THEN 1 ELSE 0 END) AS n_closed,
                    MAX(created) AS last_status_change
                FROM kit_comments
                GROUP BY complex, discipline, doc_status
            )
            SELECT complex, discipline, doc_status, n_total, n_closed, last_status_change
            FROM kit_summary
            ORDER BY discipline, complex
        """
        df_no_where = pd.read_sql(sql_no_where, conn)
        print(f"\nБез WHERE n_total = n_closed: {len(df_no_where)} строк")
        if not df_no_where.empty:
            n_equal = (df_no_where['n_total'] == df_no_where['n_closed']).sum()
            n_gt = (df_no_where['n_total'] > df_no_where['n_closed']).sum()
            print(f"  n_total == n_closed: {n_equal}")
            print(f"  n_total > n_closed:  {n_gt}")
            
            # Проверим первые 5 строк где n_total > n_closed
            if n_gt > 0:
                print(f"\nПримеры где n_total > n_closed:")
                diff = df_no_where[df_no_where['n_total'] > df_no_where['n_closed']].head(5)
                print(diff.to_string())

# ============================================================
# ШАГ 3: Сравнение SQL-запросов
# ============================================================
print("\n" + "=" * 60)
print("ШАГ 3: Сравнение SQL-запросов")
print("=" * 60)

with get_conn() as conn:
    # Проверим: есть ли в эталоне строки, которых нет в фактическом SQL
    # Эталон: документы, где ВСЕ комментарии закрыты/аннулированы
    # Фактический: JOIN -> GROUP BY -> SUM(CASE...)
    
    # Проверим: для документов из эталона — есть ли комментарии со статусом НЕ 'Закрыто'/'Аннулировано'
    row = conn.execute("""
        SELECT COUNT(DISTINCT d.id)
        FROM documents d
        WHERE UPPER(d.status) IN ('B','C')
          AND EXISTS(SELECT 1 FROM comments c WHERE c.doc_id=d.id)
          AND NOT EXISTS(
              SELECT 1 FROM comments c
              WHERE c.doc_id=d.id
                AND c.status NOT IN ('Закрыто','Аннулировано')
          )
          AND EXISTS(
              SELECT 1 FROM comments c
              WHERE c.doc_id=d.id
                AND c.status IN ('Закрыто','Аннулировано')
          )
    """).fetchone()
    print(f"Документов B/C с хотя бы одним 'Закрыто'/'Аннулировано' И ВСЕ закрыты: {row[0]}")
    
    # Проверим: сколько документов B/C имеют комментарии со статусом НЕ 'Закрыто'/'Аннулировано'
    row2 = conn.execute("""
        SELECT COUNT(DISTINCT d.id)
        FROM documents d
        WHERE UPPER(d.status) IN ('B','C')
          AND EXISTS(SELECT 1 FROM comments c WHERE c.doc_id=d.id)
          AND EXISTS(
              SELECT 1 FROM comments c
              WHERE c.doc_id=d.id
                AND c.status NOT IN ('Закрыто','Аннулировано')
          )
    """).fetchone()
    print(f"Документов B/C с хотя бы одним НЕ 'Закрыто'/'Аннулировано': {row2}")
    
    # Проверим: сколько документов B/C имеют комментарии, но ВСЕ НЕ 'Закрыто'/'Аннулировано'
    row3 = conn.execute("""
        SELECT COUNT(DISTINCT d.id)
        FROM documents d
        WHERE UPPER(d.status) IN ('B','C')
          AND EXISTS(SELECT 1 FROM comments c WHERE c.doc_id=d.id)
          AND NOT EXISTS(
              SELECT 1 FROM comments c
              WHERE c.doc_id=d.id
                AND c.status IN ('Закрыто','Аннулировано')
          )
    """).fetchone()
    print(f"Документов B/C с комментариями, но ВСЕ НЕ 'Закрыто'/'Аннулировано': {row3}")

# ============================================================
# ШАГ 4: Вызов _load_ready_for_a() напрямую
# ============================================================
print("\n" + "=" * 60)
print("ШАГ 4: Вызов _load_ready_for_a() напрямую")
print("=" * 60)

from vitro.ui.authors import _load_ready_for_a

# Сбросим кэш
try:
    _load_ready_for_a.clear()
except Exception:
    pass

df_func = _load_ready_for_a()
print(f"_load_ready_for_a(): {len(df_func)} строк")
if not df_func.empty:
    print(f"Колонки: {list(df_func.columns)}")
    print(f"Первые 5 строк:")
    print(df_func.head().to_string())
else:
    print("РЕЗУЛЬТАТ ПУСТОЙ!")
