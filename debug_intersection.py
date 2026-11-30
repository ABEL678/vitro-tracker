"""Проверка: есть ли комментарии со статусом 'Закрыто'/'Аннулировано' для документов B/C."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vitro.sqlite_db import get_conn

with get_conn() as conn:
    # Сколько документов со статусом B/C имеют комментарии со статусом 'Закрыто' или 'Аннулировано'
    row = conn.execute("""
        SELECT COUNT(DISTINCT d.id)
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND c.status IN ('Закрыто', 'Аннулировано')
    """).fetchone()
    print(f"Документов B/C с хотя бы одним 'Закрыто'/'Аннулировано': {row[0]}")

    # Сколько документов со статусом B/C имеют комментарии со статусом НЕ 'Закрыто'/'Аннулировано'
    row2 = conn.execute("""
        SELECT COUNT(DISTINCT d.id)
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
          AND c.status NOT IN ('Закрыто', 'Аннулировано')
    """).fetchone()
    print(f"Документов B/C с хотя бы одним НЕ 'Закрыто'/'Аннулировано': {row2}")

    # Сколько документов B/C имеют ТОЛЬКО 'Закрыто'/'Аннулировано'
    row3 = conn.execute("""
        SELECT COUNT(DISTINCT d.id)
        FROM documents d
        WHERE UPPER(d.status) IN ('B', 'C')
          AND EXISTS(SELECT 1 FROM comments c WHERE c.doc_id=d.id)
          AND NOT EXISTS(
              SELECT 1 FROM comments c
              WHERE c.doc_id=d.id
                AND c.status NOT IN ('Закрыто', 'Аннулировано')
          )
    """).fetchone()
    print(f"Документов B/C с ТОЛЬКО 'Закрыто'/'Аннулировано' (эталон): {row3}")

    # Посмотрим уникальные статусы комментариев для документов B/C
    rows = conn.execute("""
        SELECT c.status, COUNT(*) as cnt
        FROM documents d
        JOIN comments c ON c.doc_id = d.id
        WHERE UPPER(d.status) IN ('B', 'C')
        GROUP BY c.status
        ORDER BY cnt DESC
    """).fetchall()
    print("\nСтатусы комментариев для документов B/C:")
    for r in rows:
        print(f"  {r[0]!r:30s} -> {r[1]}")
