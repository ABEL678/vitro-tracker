import os
from dotenv import load_dotenv

load_dotenv()

VITRO_USER = os.getenv("VITRO_USER", "")
VITRO_PASSWORD = os.getenv("VITRO_PASSWORD", "")
VITRO_BASE_URL = os.getenv("VITRO_BASE_URL", "https://pdm-lakhta.ru")
VITRO_OKHTA_URL = VITRO_BASE_URL + "/okhta"

# Проверка TLS-сертификата сервера Витро.
# По умолчанию — ВКЛЮЧЕНА (безопасное значение).
# Отключать ("false") можно только временно и только для внутреннего
# контура с самоподписанным сертификатом — тогда NTLM-креденшалы
# уязвимы к перехвату (MITM).
VITRO_VERIFY_SSL = os.getenv("VITRO_VERIFY_SSL", "true").lower() == "true"

HEADERS = {"Accept": "application/json;odata=verbose"}

# Версия приложения
APP_VERSION = "1.12 от 30.11.2026"

# Префикс имён выгрузок: <код проекта>_<название объекта>_<что это>_<дата>
# Задаётся в .env. Если переменных нет (старый .env на сервере) — пустые
# строки, и имена файлов формируются по-прежнему, без префикса.
PROJECT_CODE = os.getenv("PROJECT_CODE", "")
PROJECT_NAME = os.getenv("PROJECT_NAME", "")

# Короткое название объекта — для имён файлов выгрузок (Windows/мессенджеры
# не любят длинные имена). Если не задано, `export_filename` берёт первые
# 40 символов PROJECT_NAME по границе слова. Пустая строка — не ошибка.
PROJECT_NAME_SHORT = os.getenv("PROJECT_NAME_SHORT", "")