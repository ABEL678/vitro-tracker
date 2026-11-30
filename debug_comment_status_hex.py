"""Проверка HEX-значений c.status для документов B/C."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vitro.sqlite_db import get_conn

with get_conn() as conn:
    # Посмотрим уникальные c.status для документов B/C
    rows = conn.execute("""
        SELECT c.status, COUNT(*) as cnt, HEX(c.status) as hex_val
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
        GROUP BY c.status
        ORDER BY cnt DESC
    """).fetchall()
    print("Уникальные c.status для документов B/C:")
    for r in rows:
        print(f"  status={r[0]!r:30s} cnt={r[1]:5d} hex={r[2]}")
    
    # Проверим, есть ли 'Закрыто' и 'Аннулировано'
    for status_name in ['Закрыто', 'Аннулировано']:
        row = conn.execute("""
            SELECT status, HEX(status), COUNT(*)
            FROM comments
            WHERE status = ?
            LIMIT 5
        """, (status_name,)).fetchall()
        print(f"\nСтатус {status_name!r}:")
        for r in row:
            print(f"  stored={r[0]!r:30s} hex={r[1]} cnt={r[2]}")
    
    # Проверим: есть ли комментарии со статусом 'Закрыто' или 'Аннулировано' для документов B/C
    row = conn.execute("""
        SELECT COUNT(*)
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND c.status IN ('Закрыто', 'Аннулировано')
    """).fetchone()
    print(f"\nКомментариев 'Закрыто'/'Аннулировано' для документов B/C: {row[0]}")
    
    # Проверим: есть ли комментарии со статусом, который выглядит как 'Закрыто', но содержит невидимые символы
    rows = conn.execute("""
        SELECT c.status, LENGTH(c.status) as len, HEX(c.status)
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND c.status LIKE '%Закрыто%'
        LIMIT 10
    """).fetchall()
    print("\nСтатусы, содержащие 'Закрыто', для документов B/C:")
    for r in rows:
        print(f"  status={r[0]!r:30s} len={r[1]:3d} hex={r[2]}")
    
    rows = conn.execute("""
        SELECT c.status, LENGTH(c.status) as len, HEX(c.status)
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND c.status LIKE '%Аннулировано%'
        LIMIT 10
    """).fetchall()
    print("\nСтатусы, содержащие 'Аннулировано', для документов B/C:")
    for r in rows:
        print(f"  status={r[0]!r:30s} len={r[1]:3d} hex={r[2]}")
