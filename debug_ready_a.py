"""Диагностика: почему _load_ready_for_a() возвращает пустой DataFrame."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pandas as pd
from vitro.sqlite_db import get_conn

# 1. Эталонный запрос
with get_conn() as conn:
    row = conn.execute("""
        SELECT COUNT(*) FROM documents d
        WHERE UPPER(d.status) IN ('B','C')
          AND EXISTS(SELECT 1 FROM comments c WHERE c.doc_id=d.id)
          AND NOT EXISTS(
              SELECT 1 FROM comments c
              WHERE c.doc_id=d.id
                AND c.status NOT IN ('Закрыто','Аннулировано')
          )
    """).fetchone()
    print(f"Эталонный запрос: {row[0]} листов-кандидатов")

# 2. Фактический SQL из _load_ready_for_a
with get_conn() as conn:
    sql = """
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
    df = pd.read_sql(sql, conn)
    print(f"Фактический SQL: {len(df)} строк")
    if not df.empty:
        print(f"Колонки: {list(df.columns)}")
        print(f"Уникальных discipline: {df['discipline'].nunique()}")
        print(f"NULL в discipline: {df['discipline'].isna().sum()}")
        print(f"doc_status значения: {df['doc_status'].value_counts().to_dict()}")
        print(f"n_total min/max: {df['n_total'].min()}/{df['n_total'].max()}")
        print(f"n_closed min/max: {df['n_closed'].min()}/{df['n_closed'].max()}")
        print(f"\nПервые 5 строк:")
        print(df.head().to_string())
    else:
        print("РЕЗУЛЬТАТ ПУСТОЙ!")

# 3. Проверим SQL без WHERE n_total = n_closed
with get_conn() as conn:
    sql2 = """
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
    df2 = pd.read_sql(sql2, conn)
    print(f"\nБез WHERE n_total = n_closed: {len(df2)} строк")
    if not df2.empty:
        n_equal = (df2['n_total'] == df2['n_closed']).sum()
        n_gt = (df2['n_total'] > df2['n_closed']).sum()
        print(f"  n_total == n_closed: {n_equal}")
        print(f"  n_total > n_closed:  {n_gt}")
        if n_gt > 0:
            print(f"\nПримеры где n_total > n_closed:")
            diff = df2[df2['n_total'] > df2['n_closed']].head(5)
            print(diff.to_string())
