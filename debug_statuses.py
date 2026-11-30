"""Проверка реальных значений status в таблице comments."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vitro.sqlite_db import get_conn

with get_conn() as conn:
    # Посмотрим все уникальные статусы замечаний
    rows = conn.execute("""
        SELECT status, COUNT(*) as cnt
        FROM comments
        GROUP BY status
        ORDER BY cnt DESC
    """).fetchall()
    print("Уникальные статусы в comments.status:")
    for r in rows:
        print(f"  {r[0]!r:30s} -> {r[1]}")

    # Посмотрим, есть ли 'Закрыто' и 'Аннулировано'
    for status in ['Закрыто', 'Аннулировано', 'Closed', 'Annulled']:
        row = conn.execute(
            "SELECT COUNT(*) FROM comments WHERE status = ?",
            (status,)
        ).fetchone()
        print(f"\nСтатус {status!r}: {row[0]} совпадений")
