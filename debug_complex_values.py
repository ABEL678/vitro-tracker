"""Проверка: какие значения complex в documents со статусом B/C."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vitro.sqlite_db import get_conn

with get_conn() as conn:
    # Посмотрим уникальные complex со статусом B/C
    rows = conn.execute("""
        SELECT complex, COUNT(*) as cnt
        FROM documents
        WHERE UPPER(status) IN ('B', 'C')
        GROUP BY complex
        ORDER BY cnt DESC
        LIMIT 20
    """).fetchall()
    print("Уникальные complex со статусом B/C (топ-20):")
    for r in rows:
        print(f"  {r[0]!r:30s} -> {r[1]}")
    
    # Проверим, есть ли 'АТ-РД-КЖ1-1-00'
    row = conn.execute("""
        SELECT complex, HEX(complex)
        FROM documents
        WHERE complex = 'АТ-РД-КЖ1-1-00'
        LIMIT 5
    """).fetchall()
    print(f"\nПоиск 'АТ-РД-КЖ1-1-00': {len(row)} совпадений")
    for r in row:
        print(f"  complex={r[0]!r:30s} hex={r[1]}")
