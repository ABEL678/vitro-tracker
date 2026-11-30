"""Проверка: есть ли невидимые символы в статусе комментария."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vitro.sqlite_db import get_conn

with get_conn() as conn:
    # Проверим HEX-значения для статусов 'Закрыто' и 'Аннулировано'
    rows = conn.execute("""
        SELECT DISTINCT status, LENGTH(status) as len, HEX(status) as hex_val
        FROM comments
        WHERE status LIKE '%Закрыто%' OR status LIKE '%Аннулировано%'
        LIMIT 20
    """).fetchall()
    print("HEX-значения статусов, содержащих 'Закрыто' или 'Аннулировано':")
    for r in rows:
        status = r[0]
        hex_val = r[2]
        print(f"  status={status!r:30s} len={r[1]:3d} hex={hex_val}")
    
    # Проверим, есть ли невидимые символы
    print("\nПроверка на невидимые символы:")
    for status_name in ['Закрыто', 'Аннулировано']:
        row = conn.execute("""
            SELECT status, LENGTH(status), HEX(status)
            FROM comments
            WHERE status = ?
            LIMIT 5
        """, (status_name,)).fetchall()
        print(f"\nСтатус {status_name!r}:")
        for r in row:
            print(f"  stored={r[0]!r:30s} len={r[1]:3d} hex={r[2]}")
