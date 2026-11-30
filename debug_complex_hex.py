"""Проверка: HEX для complex в documents."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vitro.sqlite_db import get_conn

with get_conn() as conn:
    # Посмотрим HEX для complex, содержащих 'КЖ13'
    rows = conn.execute("""
        SELECT complex, HEX(complex) as hex_val
        FROM documents
        WHERE complex LIKE '%КЖ13%'
        LIMIT 10
    """).fetchall()
    print("HEX-значения complex, содержащих 'КЖ13':")
    for r in rows:
        print(f"  complex={r[0]!r:30s} hex={r[1]}")
    
    # Проверим, есть ли 'АТ-РД-КЖ13-1-00'
    row = conn.execute("""
        SELECT complex, HEX(complex)
        FROM documents
        WHERE complex = 'АТ-РД-КЖ13-1-00'
        LIMIT 5
    """).fetchall()
    print(f"\nПоиск 'АТ-РД-КЖ13-1-00': {len(row)} совпадений")
    for r in row:
        print(f"  complex={r[0]!r:30s} hex={r[1]}")
