import sqlite3
c = sqlite3.connect(r'data\vitro.db')
print("=== HEX статусов замечаний у листов B/C ===")
for s, h, n in c.execute("""
    SELECT c.status, hex(c.status), COUNT(*)
    FROM comments c JOIN documents d ON c.doc_id = d.id
    WHERE UPPER(TRIM(d.status)) IN ('B','C')
    GROUP BY c.status
"""):
    print(repr(s), h, n)
print("=== Эталон с TRIM ===")
print(c.execute("""
    SELECT COUNT(*) FROM documents d
    WHERE UPPER(TRIM(d.status)) IN ('B','C')
      AND EXISTS(SELECT 1 FROM comments cc WHERE cc.doc_id = d.id)
      AND NOT EXISTS(SELECT 1 FROM comments cc WHERE cc.doc_id = d.id
          AND TRIM(cc.status) NOT IN ('Закрыто','Аннулировано'))
""").fetchone())
