"""Проверка: GROUP BY complex vs GROUP BY complex, discipline, doc_status."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pandas as pd
from vitro.sqlite_db import get_conn

# Эталонный запрос (NOT EXISTS)
with get_conn() as conn:
    row = conn.execute("""
        SELECT COUNT(DISTINCT d.complex)
        FROM documents d
        WHERE UPPER(d.status) IN ('B','C')
          AND EXISTS(SELECT 1 FROM comments c WHERE c.doc_id=d.id)
          AND NOT EXISTS(
              SELECT 1 FROM comments c
              WHERE c.doc_id=d.id
                AND c.status NOT IN ('Закрыто','Аннулировано')
          )
    """).fetchone()
    print(f"Эталон: {row[0]} уникальных комплектов-кандидатов")

# Фактический SQL с GROUP BY complex, discipline, doc_status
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
        ORDER BY complex, discipline, doc_status
    """
    df = pd.read_sql(sql, conn)
    print(f"\nБез WHERE n_total = n_closed: {len(df)} строк")
    
    # Проверим, есть ли комплекты с несколькими строками
    if not df.empty:
        complex_counts = df['complex'].value_counts()
        multi = complex_counts[complex_counts > 1]
        print(f"Комплектов с несколькими строками: {len(multi)}")
        if len(multi) > 0:
            print(f"Примеры:")
            for comp in multi.head(5).index:
                sub = df[df['complex'] == comp]
                print(f"  {comp}: {len(sub)} строк, discipline={sub['discipline'].unique()}, doc_status={sub['doc_status'].unique()}")
                print(f"    n_total={list(sub['n_total'].values)}, n_closed={list(sub['n_closed'].values)}")

    # Проверим SUM(CASE...) для нескольких строк
    if not df.empty:
        # Посмотрим первые 10 строк
        print(f"\nПервые 10 строк (complex, discipline, doc_status, n_total, n_closed):")
        for _, row in df.head(10).iterrows():
            print(f"  {row['complex'][:20]:20s} {str(row['discipline']):10s} {str(row['doc_status']):5s} "
                  f"n_total={row['n_total']:5d} n_closed={row['n_closed']:5d}")
