"""Прямая проверка: SUM(CASE WHEN c.status IN ('Закрыто', 'Аннулировано')...)"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pandas as pd
from vitro.sqlite_db import get_conn

# Прямой SQL без CTE
with get_conn() as conn:
    sql = """
        SELECT
            d.complex,
            COUNT(*) AS n_total,
            SUM(CASE WHEN c.status IN ('Закрыто', 'Аннулировано') THEN 1 ELSE 0 END) AS n_closed
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
        GROUP BY d.complex
        HAVING COUNT(*) > 0
        ORDER BY n_total DESC
        LIMIT 10
    """
    df = pd.read_sql(sql, conn)
    print("Прямой SQL (без CTE):")
    print(df.to_string())
    
    # Проверим SUM для одного комплекта
    kit = df.iloc[0]['complex']
    row = conn.execute("""
        SELECT
            COUNT(*) AS n_total,
            SUM(CASE WHEN c.status IN ('Закрыто', 'Аннулировано') THEN 1 ELSE 0 END) AS n_closed,
            SUM(CASE WHEN c.status NOT IN ('Закрыто', 'Аннулировано') THEN 1 ELSE 0 END) AS n_not_closed
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND d.complex = ?
    """, (kit,)).fetchone()
    print(f"\nДля комплекта {kit}:")
    print(f"  n_total={row['n_total']}, n_closed={row['n_closed']}, n_not_closed={row['n_not_closed']}")
    
    # Посмотрим уникальные статусы для этого комплекта
    rows = conn.execute("""
        SELECT c.status, COUNT(*) as cnt
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND d.complex = ?
        GROUP BY c.status
        ORDER BY cnt DESC
    """, (kit,)).fetchall()
    print(f"\nСтатусы комментариев для {kit}:")
    for r in rows:
        print(f"  {r[0]!r:30s} -> {r[1]}")
