"""Проверка: есть ли комментарии со статусом 'Закрыто'/'Аннулировано' для документов B/C."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vitro.sqlite_db import get_conn

with get_conn() as conn:
    # Сколько комментариев со статусом 'Закрыто' или 'Аннулировано' для документов B/C
    row = conn.execute("""
        SELECT COUNT(*)
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND c.status IN ('Закрыто', 'Аннулировано')
    """).fetchone()
    print(f"Комментариев 'Закрыто'/'Аннулировано' для документов B/C: {row[0]}")

    # Посмотрим примеры
    rows = conn.execute("""
        SELECT d.complex, d.status as doc_status, c.status as comment_status
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND c.status IN ('Закрыто', 'Аннулировано')
        LIMIT 10
    """).fetchall()
    print("\nПримеры:")
    for r in rows:
        print(f"  complex={r[0]!r:25s} doc_status={r[1]!r:5s} comment_status={r[2]!r}")

    # Проверим, что c.status действительно 'Закрыто' или 'Аннулировано'
    print("\nУникальные comment_status для документов B/C:")
    rows = conn.execute("""
        SELECT c.status, COUNT(*) as cnt
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
        GROUP BY c.status
        ORDER BY cnt DESC
    """).fetchall()
    for r in rows:
        print(f"  {r[0]!r:30s} -> {r[1]}")
