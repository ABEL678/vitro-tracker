#!/usr/bin/env python3
"""
Публикация локальной БД Vitro-tracker на сервер.

Порядок работы:
  1. Проверяет локальную БД: PRAGMA quick_check = ok, count(*) по comments/documents.
     Перед копированием делает WAL-checkpoint: все свежие записи из -wal
     должны попасть в основной файл vitro.db.
  2. Проверяет SSH-доступ к серверу по ключу (без пароля).
  3. Копирует локальный data/vitro.db на сервер во временный файл
     data/vitro.db.new.
  4. На сервере: проверяет vitro.db.new (quick_check + счётчики совпадают
     с локальными), останавливает службу, ПЕРЕНОСИТ серверные правки из
     текущей серверной БД в новую (категории замечаний, план выдачи —
     plan_kits/plan_drawings, исключённые листы ui_exclusions), проверяет
     новую БД ещё раз, сохраняет предыдущую как vitro.db.prev, ставит новую,
     возвращает владельца, запускает службу.
     Если служба не поднялась — возвращает vitro.db.prev и запускает службу
     (автооткат).
  5. Пишет итог в data/auto_publish.log.

Коды возврата: 0 — успех, 1 — ошибка.

Запуск вручную:
    .venv\\Scripts\\python.exe scripts\\publish_db_to_server.py
    .venv\\Scripts\\python.exe scripts\\publish_db_to_server.py --dry-run

Настройки (по умолчанию — ниже; переопределяются переменными окружения
или строкой в .env):
    SERVER_SSH_HOST=217.28.221.254
    SERVER_SSH_PORT=22
    SERVER_SSH_USER=root
    SERVER_SSH_KEY=C:\\Users\\ABEL\\.ssh\\id_ed25519_vitro
    SERVER_REMOTE_DIR=/opt/vitro-tracker
    SERVER_SERVICE=vitro-tracker
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except Exception:
    pass

DEFAULT_DB = ROOT / "data" / "vitro.db"
LOG_FILE = ROOT / "data" / "auto_publish.log"

HOST = os.getenv("SERVER_SSH_HOST", "217.28.221.254")
PORT = os.getenv("SERVER_SSH_PORT", "22")
USER = os.getenv("SERVER_SSH_USER", "root")
KEY = Path(os.getenv("SERVER_SSH_KEY", str(Path.home() / ".ssh" / "id_ed25519_vitro")))
REMOTE_DIR = os.getenv("SERVER_REMOTE_DIR", "/opt/vitro-tracker")
SERVICE = os.getenv("SERVER_SERVICE", "vitro-tracker")

TABLES_TO_VERIFY = ("comments", "documents")

# SSH-опции: без пароля (BatchMode), с ограничением времени установки связи,
# новый ключ сервера принимается автоматически только при первом входе.
SSH_OPTS = [
    "-o", "BatchMode=yes",
    "-o", "ConnectTimeout=20",
    "-o", "StrictHostKeyChecking=accept-new",
]


def log(text: str) -> None:
    """Строка в data/auto_publish.log (UTF-8 без BOM, LF) + вывод в консоль."""
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} | {text}"
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
    except OSError as exc:
        print(f"Не удалось записать в {LOG_FILE}: {exc}", file=sys.stderr)
    try:
        print(line)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "utf-8"
        print(line.encode(enc, errors="replace").decode(enc, errors="replace"))


def count_rows(conn: sqlite3.Connection) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in TABLES_TO_VERIFY:
        try:
            out[table] = int(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        except sqlite3.Error:
            out[table] = -1
    return out


def check_local(db_path: Path) -> tuple[dict[str, int] | None, str]:
    """Проверка локальной БД: quick_check и счётчики. Вернёт (counts, ошибка)."""
    if not db_path.is_file():
        return None, f"локальная БД не найдена: {db_path}"
    try:
        uri = "file:" + db_path.resolve().as_posix() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=30)
        try:
            quick = conn.execute("PRAGMA quick_check").fetchone()[0]
            counts = count_rows(conn)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return None, f"не удалось открыть локальную БД: {exc}"

    if str(quick).lower() != "ok":
        return None, f"локальная БД не прошла quick_check: {quick}"
    for table, value in counts.items():
        if value <= 0:
            return None, (f"в локальной БД пустая таблица {table} ({value} строк) — "
                          f"похоже, база не синхронизирована")
    return counts, ""


def checkpoint_local(db_path: Path) -> str:
    """
    Сбрасывает WAL локальной БД в основной файл.
    Пустая строка — всё хорошо, иначе описание проблемы.
    """
    try:
        conn = sqlite3.connect(str(db_path), timeout=30)
        try:
            row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return f"WAL-checkpoint не выполнен: {exc}"

    # PRAGMA возвращает (busy, log, checkpointed); busy=1 — база занята.
    if row and int(row[0]) != 0:
        return "локальная БД занята другим процессом — закройте локальное приложение и повторите"

    wal = Path(str(db_path) + "-wal")
    if wal.exists() and wal.stat().st_size > 0:
        return (f"после checkpoint остался непустой WAL ({wal.stat().st_size} Б) — "
                f"закройте локальное приложение и повторите")
    return ""


# Код переноса серверных правок (выполняется на сервере в venv проекта).
# Старая серверная БД — аргумент 1 (открывается на чтение с WAL), новая —
# аргумент 2 (в неё переносятся правки). Логика повторяет правила сохранения
# проекта: категории замечаний привязаны к ID замечания (как в save_all),
# сроки/план комплектов и чертежи не затираются (как в upsert_plan_kits).
MERGE_EDITS_PY = r'''
import sqlite3, sys

old_path, new_path = sys.argv[1], sys.argv[2]
old = sqlite3.connect(old_path, timeout=30)
old.row_factory = sqlite3.Row
new = sqlite3.connect(new_path, timeout=30)
new.row_factory = sqlite3.Row

def has_table(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None

def table_cols(conn, name):
    return [r[1] for r in conn.execute("PRAGMA table_info(" + name + ")")]

stats = {}

# 1. Категории замечаний (comments.category*): правка привязана к ID замечания.
if has_table(old, "comments") and has_table(new, "comments"):
    cat_cols = ["category", "category_date", "category_user",
                "category_version", "category_updated_at"]
    old_set = set(table_cols(old, "comments"))
    new_set = set(table_cols(new, "comments"))
    cat_cols = [c for c in cat_cols if c in old_set and c in new_set]
    updated = 0
    if "category" in cat_cols:
        sel = "SELECT id, " + ", ".join(cat_cols) + " FROM comments"
        new_map = {r["id"]: dict(r) for r in new.execute(sel)}
        for r in old.execute(sel):
            o = dict(r)
            cid = o["id"]
            n = new_map.get(cid)
            if n is None:
                continue
            o_ver = int(o.get("category_version") or 0)
            o_upd = o.get("category_updated_at") or ""
            # у сервера правки категории нет — переносить нечего
            if o.get("category") is None and not o_upd and o_ver == 0:
                continue
            n_ver = int(n.get("category_version") or 0)
            n_upd = n.get("category_updated_at") or ""
            # берём серверную правку, если она не старше локальной
            take_old = (o_upd, o_ver) > (n_upd, n_ver) or (
                (o_upd, o_ver) == (n_upd, n_ver)
                and o.get("category") != n.get("category")
            )
            if take_old:
                new.execute(
                    "UPDATE comments SET " + ", ".join(c + "=?" for c in cat_cols)
                    + " WHERE id=?",
                    [o[c] for c in cat_cols] + [cid],
                )
                updated += 1
    stats["категорий"] = updated

# 2. План комплектов (plan_kits): сроки готовности, пояснения, статусы.
if has_table(old, "plan_kits") and has_table(new, "plan_kits"):
    old_set = set(table_cols(old, "plan_kits"))
    new_set = set(table_cols(new, "plan_kits"))
    cols = [c for c in table_cols(old, "plan_kits") if c in new_set]
    inserted = updated = 0
    if "code" in cols:
        new_by_code = {r["code"]: dict(r)
                       for r in new.execute("SELECT * FROM plan_kits")}
        for r in old.execute("SELECT " + ", ".join(cols) + " FROM plan_kits"):
            o = dict(r)
            code = o.get("code")
            if not code:
                continue
            n = new_by_code.get(code)
            if n is None:
                new.execute(
                    "INSERT INTO plan_kits (" + ", ".join(cols) + ") VALUES ("
                    + ", ".join("?" * len(cols)) + ")",
                    [o[c] for c in cols],
                )
                inserted += 1
                continue
            o_upd = o.get("updated_at") or ""
            n_upd = n.get("updated_at") or ""
            take_old = bool(o_upd) and (not n_upd or o_upd >= n_upd)
            if not take_old and not o_upd and not n_upd:
                # без отметок времени: переносим только непустые поля,
                # чтобы не затереть данные локальной базы пустыми
                fill = [c for c in cols if c != "code" and o.get(c) not in (None, "")
                        and n.get(c) in (None, "")]
                if fill:
                    new.execute(
                        "UPDATE plan_kits SET " + ", ".join(c + "=?" for c in fill)
                        + " WHERE code=?",
                        [o[c] for c in fill] + [code],
                    )
                    updated += 1
            elif take_old:
                set_cols = [c for c in cols if c != "code"]
                new.execute(
                    "UPDATE plan_kits SET " + ", ".join(c + "=?" for c in set_cols)
                    + " WHERE code=?",
                    [o[c] for c in set_cols] + [code],
                )
                updated += 1
    stats["план комплектов"] = "добавлено %d, обновлено %d" % (inserted, updated)

# 3. Ведомости чертежей (plan_drawings): для комплектов, которые есть на
# сервере, серверные строки считаются актуальными.
if has_table(old, "plan_drawings") and has_table(new, "plan_drawings"):
    new_set = set(table_cols(new, "plan_drawings"))
    cols = [c for c in table_cols(old, "plan_drawings")
            if c in new_set and c != "id"]
    copied = 0
    if "kit_code" in cols:
        rows = old.execute(
            "SELECT " + ", ".join(cols) + " FROM plan_drawings"
        ).fetchall()
        kits = sorted({r["kit_code"] for r in rows if r["kit_code"]})
        if kits:
            ph = ",".join("?" * len(kits))
            new.execute("DELETE FROM plan_drawings WHERE kit_code IN (" + ph + ")",
                        tuple(kits))
            new.executemany(
                "INSERT INTO plan_drawings (" + ", ".join(cols) + ") VALUES ("
                + ", ".join("?" * len(cols)) + ")",
                [[r[c] for c in cols] for r in rows],
            )
            copied = len(rows)
    stats["строк чертежей"] = copied

# 4. Настройка «Исключённые листы» (ui_exclusions).
if has_table(old, "ui_exclusions") and has_table(new, "ui_exclusions"):
    new_set = set(table_cols(new, "ui_exclusions"))
    cols = [c for c in table_cols(old, "ui_exclusions")
            if c in new_set and c != "id"]
    copied = 0
    if cols:
        rows = old.execute(
            "SELECT " + ", ".join(cols) + " FROM ui_exclusions"
        ).fetchall()
        if rows:
            new.execute("DELETE FROM ui_exclusions")
            new.executemany(
                "INSERT INTO ui_exclusions (" + ", ".join(cols) + ") VALUES ("
                + ", ".join("?" * len(cols)) + ")",
                [[r[c] for c in cols] for r in rows],
            )
            copied = len(rows)
    stats["исключений листов"] = copied

new.commit()
new.close()
# Слить WAL старой БД в основной файл — чтобы откат на неё был полным.
try:
    old.execute("PRAGMA wal_checkpoint(TRUNCATE)")
except sqlite3.Error as exc:
    print("ПРЕДУПРЕЖДЕНИЕ: checkpoint старой БД:", exc)
old.close()
print("Правки с сервера перенесены: "
      + ", ".join("%s: %s" % (k, v) for k, v in stats.items()))
'''


def build_remote_script(counts: dict[str, int]) -> str:
    """Bash-скрипт, который выполняется на сервере после загрузки vitro.db.new."""
    script = r"""
set -u
REMOTE_DIR="__REMOTE_DIR__"
SERVICE="__SERVICE__"
DB="$REMOTE_DIR/data/vitro.db"
NEW="$REMOTE_DIR/data/vitro.db.new"
PREV="$REMOTE_DIR/data/vitro.db.prev"
export PYTHONIOENCODING=utf-8

fail() { echo "ERR: $1"; exit "${2:-1}"; }

# На сервере виртуальное окружение может называться .venv или venv
# (в рабочей установке — venv/bin/python3). Ищем по порядку.
if [ -x "$REMOTE_DIR/.venv/bin/python" ]; then
    PY="$REMOTE_DIR/.venv/bin/python"
elif [ -x "$REMOTE_DIR/venv/bin/python3" ]; then
    PY="$REMOTE_DIR/venv/bin/python3"
elif [ -x "$REMOTE_DIR/venv/bin/python" ]; then
    PY="$REMOTE_DIR/venv/bin/python"
else
    fail "не найден python в $REMOTE_DIR/.venv или $REMOTE_DIR/venv" 11
fi

[ -f "$NEW" ] || fail "временный файл не найден: $NEW" 10
[ -f "$DB" ] || fail "боевая БД не найдена: $DB" 13

"$PY" - "$NEW" <<'PYCHECK'
import sqlite3, sys
p = sys.argv[1]
conn = sqlite3.connect("file:" + p + "?mode=ro", uri=True, timeout=30)
q = conn.execute("PRAGMA quick_check").fetchone()[0]
c = conn.execute("SELECT count(*) FROM comments").fetchone()[0]
d = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
conn.close()
print("новый файл: quick_check=%s comments=%s documents=%s" % (q, c, d))
if str(q).lower() != "ok":
    sys.exit("новый файл не прошёл quick_check")
if c != __COMMENTS__ or d != __DOCUMENTS__:
    sys.exit("счётчики не совпали: ожидалось comments=__COMMENTS__ documents=__DOCUMENTS__")
PYCHECK
rc=$?
if [ $rc -ne 0 ]; then
    rm -f "$NEW"
    fail "проверка нового файла не прошла" 12
fi

OWNER=$(stat -c '%U:%G' "$DB") || fail "не удалось определить владельца $DB" 14
echo "владелец БД: $OWNER"

systemctl stop "$SERVICE" || fail "не удалось остановить службу $SERVICE" 15
sleep 1
if systemctl is-active --quiet "$SERVICE"; then
    fail "служба $SERVICE не остановилась" 16
fi

# Перенос серверных правок (категории, план, исключения) в новую БД.
"$PY" - "$DB" "$NEW" <<'PYMERGE'
__MERGE_PY__
PYMERGE
mrc=$?
if [ $mrc -ne 0 ]; then
    echo "ERR: перенос серверных правок не удался — возвращаю службу как была"
    rm -f "$NEW"
    systemctl start "$SERVICE" >/dev/null 2>&1 || true
    sleep 2
    if systemctl is-active --quiet "$SERVICE"; then
        echo "ROLLBACK_OK: служба на старой БД"
    else
        echo "ROLLBACK_FAIL: служба не работает — нужна ручная проверка"
    fi
    exit 20
fi

# Повторная проверка новой БД после переноса правок.
"$PY" - "$NEW" <<'PYCHECK2'
import sqlite3, sys
p = sys.argv[1]
conn = sqlite3.connect("file:" + p + "?mode=ro", uri=True, timeout=30)
q = conn.execute("PRAGMA quick_check").fetchone()[0]
conn.close()
print("после переноса правок: quick_check=%s" % q)
if str(q).lower() != "ok":
    sys.exit("объединённая БД не прошла quick_check")
PYCHECK2
if [ $? -ne 0 ]; then
    echo "ERR: проверка объединённой БД не прошла — возвращаю службу как была"
    rm -f "$NEW"
    systemctl start "$SERVICE" >/dev/null 2>&1 || true
    sleep 2
    if systemctl is-active --quiet "$SERVICE"; then
        echo "ROLLBACK_OK: служба на старой БД"
    else
        echo "ROLLBACK_FAIL: служба не работает — нужна ручная проверка"
    fi
    exit 21
fi

rm -f "${DB}-wal" "${DB}-shm"

if ! mv -f "$DB" "$PREV"; then
    echo "ERR: не удалось сохранить предыдущую БД — возвращаю службу как была"
    systemctl start "$SERVICE" >/dev/null 2>&1 || true
    exit 17
fi
if ! mv -f "$NEW" "$DB"; then
    echo "ERR: не удалось поставить новую БД — возвращаю предыдущую"
    mv -f "$PREV" "$DB"
    chown "$OWNER" "$DB" 2>/dev/null || true
    systemctl start "$SERVICE" >/dev/null 2>&1 || true
    exit 18
fi
chown "$OWNER" "$DB" || echo "ПРЕДУПРЕЖДЕНИЕ: chown $OWNER не выполнен"

systemctl start "$SERVICE"
sleep 3
if systemctl is-active --quiet "$SERVICE"; then
    echo "OK: служба $SERVICE запущена на новой БД"
    exit 0
fi

echo "ОШИБКА: служба $SERVICE не поднялась — откат на предыдущую БД"
systemctl stop "$SERVICE" >/dev/null 2>&1 || true
rm -f "${DB}-wal" "${DB}-shm"
if [ -f "$PREV" ]; then
    mv -f "$PREV" "$DB"
    chown "$OWNER" "$DB" 2>/dev/null || true
fi
systemctl start "$SERVICE" >/dev/null 2>&1 || true
sleep 2
if systemctl is-active --quiet "$SERVICE"; then
    echo "ROLLBACK_OK: предыдущая БД восстановлена, служба работает"
else
    echo "ROLLBACK_FAIL: служба не работает — нужна ручная проверка на сервере"
fi
exit 19
"""
    return (script
            .replace("__REMOTE_DIR__", REMOTE_DIR)
            .replace("__SERVICE__", SERVICE)
            .replace("__MERGE_PY__", MERGE_EDITS_PY.strip())
            .replace("__COMMENTS__", str(counts["comments"]))
            .replace("__DOCUMENTS__", str(counts["documents"])))


def ssh_cmd() -> list[str]:
    return ["ssh", "-i", str(KEY), "-p", PORT, *SSH_OPTS, f"{USER}@{HOST}"]


def scp_cmd(local_db: Path, remote_file: str) -> list[str]:
    return [
        "scp",
        "-i", str(KEY),
        "-P", PORT,
        *SSH_OPTS,
        str(local_db),
        f"{USER}@{HOST}:{remote_file}",
    ]


def run_cmd(cmd: list[str], input_text: str | None = None,
            timeout: int = 300) -> subprocess.CompletedProcess:
    # Передаём stdin байтами: на Windows текстовый режим добавляет CR,
    # и серверный bash получает испорченный скрипт с \r\n.
    data = None
    if input_text is not None:
        data = input_text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    res = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout)
    return subprocess.CompletedProcess(
        cmd, res.returncode,
        (res.stdout or b"").decode("utf-8", errors="replace"),
        (res.stderr or b"").decode("utf-8", errors="replace"),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Публикация локальной БД Vitro-tracker на сервер "
                    "(с проверкой, переносом серверных правок и автооткатом).")
    parser.add_argument("--db", default=str(DEFAULT_DB),
                        help="путь к локальной БД (по умолчанию data/vitro.db)")
    parser.add_argument("--dry-run", action="store_true",
                        help="только проверить локальную БД и показать команды, ничего не отправлять")
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    remote_db = f"{REMOTE_DIR}/data/vitro.db"
    remote_new = f"{REMOTE_DIR}/data/vitro.db.new"

    log(f"Старт публикации: {db_path} → {USER}@{HOST}:{remote_db}")

    counts, err = check_local(db_path)
    if err:
        log(f"ОШИБКА: {err}")
        return 1
    rows_txt = ", ".join(f"{k}={v}" for k, v in counts.items())
    log(f"Локальная БД в порядке: {rows_txt}")

    if args.dry_run:
        log("DRY-RUN: отправка не выполняется")
        log(f"  ssh: {' '.join(ssh_cmd())}")
        log(f"  scp: {' '.join(scp_cmd(db_path, remote_new))}")
        log("  далее на сервере: проверка vitro.db.new, stop службы, перенос "
            "серверных правок (категории, план, исключения), замена БД, start с откатом")
        return 0

    wal_err = checkpoint_local(db_path)
    if wal_err:
        log(f"ОШИБКА: {wal_err}")
        return 1

    if not KEY.is_file():
        log(f"ОШИБКА: не найден SSH-ключ {KEY}. "
            f"Создайте ключ и добавьте его на сервер (см. инструкцию).")
        return 1

    # 1. Проверка SSH-доступа
    try:
        probe = run_cmd(ssh_cmd() + ["echo SSH_OK"], timeout=40)
    except Exception as exc:  # noqa: BLE001
        log(f"ОШИБКА: SSH не запустился: {exc}")
        return 1
    if probe.returncode != 0 or "SSH_OK" not in (probe.stdout or ""):
        detail = (probe.stderr or probe.stdout or "").strip()
        log(f"ОШИБКА: нет SSH-доступа к {USER}@{HOST}: {detail[:400]}")
        return 1
    log("SSH-доступ проверен")

    # 2. Загрузка БД во временный файл на сервере
    log(f"Копирую БД на сервер ({db_path.stat().st_size / 1024 / 1024:.1f} МБ)…")
    try:
        up = run_cmd(scp_cmd(db_path, remote_new), timeout=1800)
    except subprocess.TimeoutExpired:
        log("ОШИБКА: копирование БД на сервер не уложилось в 30 минут")
        return 1
    if up.returncode != 0:
        detail = (up.stderr or up.stdout or "").strip()
        log(f"ОШИБКА: scp завершился с кодом {up.returncode}: {detail[:400]}")
        return 1
    log("Файл загружен на сервер: vitro.db.new")

    # 3. Проверка, перенос правок и подмена на сервере
    remote_script = build_remote_script(counts)
    try:
        res = run_cmd(ssh_cmd() + ["bash -s"], input_text=remote_script, timeout=600)
    except subprocess.TimeoutExpired:
        log("ОШИБКА: удалённый скрипт не завершился за 10 минут — проверьте сервер вручную")
        return 1

    out = (res.stdout or "").strip()
    err_out = (res.stderr or "").strip()
    if out:
        for line in out.splitlines():
            log(f"  сервер: {line}")
    if err_out:
        for line in err_out.splitlines():
            log(f"  сервер (stderr): {line}")

    if res.returncode == 0:
        log("Публикация завершена успешно")
        return 0

    if "ROLLBACK_OK" in out:
        log(f"ОШИБКА публикации (код {res.returncode}): выполнен откат, сервер на предыдущей БД")
    elif "ROLLBACK_FAIL" in out:
        log(f"ОШИБКА публикации (код {res.returncode}): ОТКАТ НЕ УДАЛСЯ — служба на сервере не работает!")
    else:
        log(f"ОШИБКА публикации (код {res.returncode}): см. сообщения сервера выше")
    return 1


if __name__ == "__main__":
    sys.exit(main())
