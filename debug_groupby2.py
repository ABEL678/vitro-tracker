"""Проверка: GROUP BY complex vs GROUP BY complex, discipline, doc_status."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pandas as pd
from vitro.sqlite_db import get_conn

# Фактический SQL с GROUP BY complex (без discipline, doc_status)
with get_conn() as conn:
    sql = """
        WITH kit_comments AS (
            SELECT
                d.complex,
                c.id AS comment_id,
                c.status AS comment_status,
                c.created
            FROM documents d
            JOIN comments c ON c.doc_id = d.id
            WHERE UPPER(d.status) IN ('B', 'C')
        ),
        kit_summary AS (
            SELECT
                complex,
                COUNT(*) AS n_total,
                SUM(CASE WHEN comment_status IN ('Закрыто', 'Аннулировано') THEN 1 ELSE 0 END) AS n_closed,
                MAX(created) AS last_status_change
            FROM kit_comments
            GROUP BY complex
        )
        SELECT complex, n_total, n_closed, last_status_change
        FROM kit_summary
        WHERE n_total = n_closed AND n_total > 0
        ORDER BY complex
    """
    df = pd.read_sql(sql, conn)
    print(f"GROUP BY complex: {len(df)} строк")
    if not df.empty:
        print(f"Первые 5 строк:")
        print(df.head().to_string())
    else:
        print("РЕЗУЛЬТАТ ПУСТОЙ!")
        
        # Проверим без WHERE
        sql2 = """
            WITH kit_comments AS (
                SELECT
                    d.complex,
                    c.id AS comment_id,
                    c.status AS comment_status,
                    c.created
                FROM documents d
                JOIN comments c ON c.doc_id = d.id
                WHERE UPPER(d.status) IN ('B', 'C')
            ),
            kit_summary AS (
                SELECT
                    complex,
                    COUNT(*) AS n_total,
                    SUM(CASE WHEN comment_status IN ('Закрыто', 'Аннулировано') THEN 1 ELSE 0 END) AS n_closed,
                    MAX(created) AS last_status_change
                FROM kit_comments
                GROUP BY complex
            )
            SELECT complex, n_total, n_closed, last_status_change
            FROM kit_summary
            ORDER BY complex
        """
        df2 = pd.read_sql(sql2, conn)
        print(f"\nБез WHERE: {len(df2)} строк")
        if not df2.empty:
            n_equal = (df2['n_total'] == df2['n_closed']).sum()
            n_gt = (df2['n_total'] > df2['n_closed']).sum()
            print(f"  n_total == n_closed: {n_equal}")
            print(f"  n_total > n_closed:  {n_gt}")
            if n_gt > 0:
                print(f"\nПримеры где n_total > n_closed:")
                diff = df2[df2['n_total'] > df2['n_closed']].head(5)
                print(diff.to_string())
