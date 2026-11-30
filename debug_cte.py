"""Проверка CTE: что такое comment_status."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pandas as pd
from vitro.sqlite_db import get_conn

# Проверим CTE без агрегации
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
        )
        SELECT complex, comment_status, COUNT(*) as cnt
        FROM kit_comments
        WHERE complex = 'АТ-РД-КЖ13-1-00'
        GROUP BY comment_status
        ORDER BY cnt DESC
        LIMIT 10
    """
    df = pd.read_sql(sql, conn)
    print("CTE kit_comments для АТ-РД-КЖ13-1-00:")
    print(df.to_string())
    
    # Проверим SUM(CASE...) для этого комплекта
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
        WHERE complex = 'АТ-РД-КЖ13-1-00'
        ORDER BY discipline, doc_status
    """
    df2 = pd.read_sql(sql2, conn)
    print(f"\nCTE kit_summary для АТ-РД-КЖ13-1-00:")
    print(df2.to_string())
