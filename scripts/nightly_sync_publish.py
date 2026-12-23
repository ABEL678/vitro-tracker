#!/usr/bin/env python3
"""
Ночной конвейер Vitro-tracker:
  1. Синхронизация локальной БД с Витрокад (sync_runner.py) — с рабочего ПК,
     IP которого есть в белом списке Витро.
  2. Только при успешной синхронизации — публикация БД на сервер
     (scripts/publish_db_to_server.py: проверка, перенос серверных правок,
     замена, автооткат).

Запускается из Планировщика задач Windows ежедневно в 03:00 (МСК), но может
быть запущен и вручную:
    .venv\\Scripts\\python.exe scripts\\nightly_sync_publish.py

Журнал: data/nightly_sync.log.

Коды возврата:
  0 — синхронизация и публикация прошли успешно;
  1 — ошибка синхронизации (публикация отменена) или ошибка публикации;
  2 — предыдущий запуск ещё выполняется (повторный запуск пропущен).
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LOG_FILE = ROOT / "data" / "nightly_sync.log"
LOCK_FILE = ROOT / "data" / "nightly_sync.lock"
SYNC_SCRIPT = ROOT / "sync_runner.py"
PUBLISH_SCRIPT = ROOT / "scripts" / "publish_db_to_server.py"

LOCK_STALE_SECONDS = 6 * 3600
SYNC_TIMEOUT = 3600
PUBLISH_TIMEOUT = 3600


def say(text: str) -> None:
    """Печать в консоль с защитой от cp1251 (эмодзи из вывода синка)."""
    try:
        print(text)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "utf-8"
        print(text.encode(enc, errors="replace").decode(enc, errors="replace"))


def log(text: str) -> None:
    """Строка в data/nightly_sync.log (UTF-8 без BOM, LF) + вывод в консоль."""
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} | {text}"
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
    except OSError as exc:
        print(f"Не удалось записать в {LOG_FILE}: {exc}", file=sys.stderr)
    say(line)


def acquire_lock() -> bool:
    """Защита от параллельного запуска. True — блокировка получена."""
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    if LOCK_FILE.exists():
        age = time.time() - LOCK_FILE.stat().st_mtime
        if age < LOCK_STALE_SECONDS:
            return False
        # старый файл от прерванного запуска — убираем
        try:
            LOCK_FILE.unlink()
        except OSError:
            return False
    try:
        with open(LOCK_FILE, "x", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} pid={os.getpid()}\n")
    except FileExistsError:
        return False
    except OSError as exc:
        log(f"Предупреждение: не удалось создать файл блокировки ({exc}) — продолжаю без него")
    return True


def release_lock() -> None:
    try:
        LOCK_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def child_env() -> dict:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def run_step(title: str, cmd: list[str], timeout: int) -> tuple[int, str]:
    """Запускает шаг, пишет его вывод в журнал. Возвращает (код, вывод)."""
    log(f"— {title}: старт")
    try:
        res = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=child_env(),
        )
    except subprocess.TimeoutExpired:
        log(f"— {title}: ПРЕВЫШЕН ЛИМИТ ВРЕМЕНИ ({timeout // 60} мин)")
        return 1, ""
    except Exception as exc:  # noqa: BLE001
        log(f"— {title}: не удалось запустить процесс: {exc}")
        return 1, ""

    output = ((res.stdout or "") + ("\n" + res.stderr if res.stderr else "")).strip()
    for line in output.splitlines():
        log(f"    {line}")
    log(f"— {title}: завершено с кодом {res.returncode}")
    return res.returncode, output


def main() -> int:
    if not acquire_lock():
        log("Предыдущий ночной запуск ещё выполняется — этот запуск пропущен")
        return 2

    try:
        log("===== Ночной запуск: синхронизация + публикация =====")

        if not SYNC_SCRIPT.is_file():
            log(f"ОШИБКА: не найден {SYNC_SCRIPT}")
            return 1
        if not PUBLISH_SCRIPT.is_file():
            log(f"ОШИБКА: не найден {PUBLISH_SCRIPT}")
            return 1

        # 1. Синхронизация с Витрокад
        t0 = time.time()
        rc_sync, _ = run_step(
            "Синхронизация с Витрокад",
            [sys.executable, str(SYNC_SCRIPT)],
            SYNC_TIMEOUT,
        )
        log(f"Синхронизация заняла {time.time() - t0:.1f} сек")
        if rc_sync != 0:
            log("ОШИБКА синхронизации — публикация на сервер ОТМЕНЕНА, "
                "сервер остаётся на предыдущей БД")
            return 1

        # 2. Публикация на сервер
        t1 = time.time()
        rc_pub, _ = run_step(
            "Публикация БД на сервер",
            [sys.executable, str(PUBLISH_SCRIPT)],
            PUBLISH_TIMEOUT,
        )
        log(f"Публикация заняла {time.time() - t1:.1f} сек")
        if rc_pub != 0:
            log("ОШИБКА публикации — подробности в data/auto_publish.log")
            return 1

        log("===== Ночной запуск завершён успешно =====")
        return 0
    finally:
        release_lock()


if __name__ == "__main__":
    sys.exit(main())
