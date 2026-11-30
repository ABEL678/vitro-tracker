"""Проверка: HEX для complex в documents."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vitro.sqlite_db import get_conn

with get_conn() as conn:
    # Посмотрим HEX для complex, содержащих 'КЖ'
    rows = conn.execute("""
        SELECT complex, HEX(complex) as hex_val
        FROM documents
        WHERE complex LIKE '%КЖ%'
        LIMIT 10
    """).fetchall()
    print("HEX-значения complex, содержащих 'КЖ':")
    for r in rows:
        print(f"  complex={r[0]!r:30s} hex={r[1]}")
    
    # Посмотрим первые 10 уникальных complex
    rows = conn.execute("""
        SELECT DISTINCT complex, HEX(complex)
        FROM documents
        WHERE complex IS NOT NULL
        LIMIT 10
    """).fetchall()
    print("\nПервые 10 уникальных complex:")
    for r in rows:
        print(f"  complex={r[0]!r:30s} hex={r[1]}")
