"""Настройки и справочники — всё в одном месте.

Секреты (пароль модератора, ключ подписи cookie) в коде НЕ хранятся:
они берутся из переменных окружения или из папки instance/, которая не попадает в git.
"""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
# Локальные настройки из файла .env (он в .gitignore). Уже заданные переменные окружения он не перезаписывает.
load_dotenv(BASE_DIR / ".env", override=False)

INSTANCE_DIR = Path(os.environ.get("INSTANCE_DIR", BASE_DIR / "instance"))
DB_PATH = Path(os.environ.get("DB_PATH", INSTANCE_DIR / "appeals.db"))  # SQLite: только для локального запуска и тестов

# Боевая база — PostgreSQL в Supabase. Строка подключения: Supabase → Connect → Session pooler.
# Если DATABASE_URL не задан, приложение работает на локальном SQLite (DB_PATH).
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

# ---------- Справочники (единственный источник правды; база и шаблоны берут отсюда) ----------
CATEGORIES = {
    "tech": "Техника",
    "room": "Кабинет",
    "canteen": "Столовая",
    "idea": "Идея",
    "other": "Другое",
}
DORMITORY_FLOORS = {
    1: ((3, "Прачечная"), (11, "Кулинарная студия"), (14, "Комната для занятий шитьём")),
    2: ((32, "Комната отдыха"), (33, "Комната для самоподготовки")),
    3: ((51, "Комната отдыха"), (52, "Комната для самоподготовки")),
}
DORMITORY_TOPICS = {
    "maintenance": "Ремонт и быт",
    "water": "Вода и отопление",
    "laundry": "Прачечная",
    "internet": "Интернет",
    "quiet": "Тишина и отдых",
    "study": "Самоподготовка",
    "other": "Другое",
}
COMMUNITY_STATES = {"pending": "На проверке", "published": "Опубликовано", "hidden": "Скрыто"}
PUBLIC_TEXT_MAX = 500
COMMENT_MAX = 500
COMMUNITY_PAGE_SIZE = 20
COMMENT_LIMIT = 5
COMMENT_IP_LIMIT = 50
COMMENT_WINDOW = 10 * 60
STATUSES = {
    "new": "Новое",
    "in_progress": "В работе",
    "resolved": "Решено",
    "rejected": "Отклонено",
}
# Разрешённые переходы статусов. Из «решено» и «отклонено» выхода нет.
NEXT_STATUSES = {
    "new": ["in_progress"],
    "in_progress": ["resolved", "rejected"],
    "resolved": [],
    "rejected": [],
}
STATUS_HINTS = {
    "new": "Обращение получено. Модератор скоро возьмёт его в работу.",
    "in_progress": "Модератор уже занимается вашим обращением.",
    "resolved": "Вопрос решён.",
    "rejected": "Обращение отклонено. Причина указана ниже.",
}

# ---------- Ограничения на длину ----------
TEXT_MAX = 1000
ROOM_MAX = 20
SCHOOL_ROOMS_MAX = 80
SCHOOL_FLOOR_MAX = 99
REPLY_MAX = 2000
REASON_MAX = 500

# ---------- Лимиты (проверяются на сервере, см. security.py) ----------
DEVICE_LIMIT = 3                      # обращений с одного устройства...
SUBMIT_WINDOW = 60 * 60               # ...за этот период (1 час)
IP_LIMIT = int(os.environ.get("IP_LIMIT", "30"))   # запасной потолок на один IP (в школе много учеников за одним IP)
LOOKUP_FAIL_LIMIT = 10                # неверных кодов с ОДНОГО УСТРОЙСТВА (cookie)...
LOOKUP_WINDOW = 10 * 60               # ...за 10 минут
LOOKUP_IP_FAIL_LIMIT = 100            # запасной потолок на весь IP (в школе много учеников за одним IP)
LOGIN_FAIL_LIMIT = 5                  # неверных паролей модератора с ОДНОГО УСТРОЙСТВА (cookie)...
LOGIN_WINDOW = 15 * 60                # ...за 15 минут
LOGIN_IP_FAIL_LIMIT = 25              # запасной потолок на весь IP: без него очистка cookie обнуляла бы лимит
PAGE_SIZE = 50                        # обращений на одной странице у модератора

# ---------- Хостинг ----------
TRUST_PROXY = os.environ.get("TRUST_PROXY") == "1"       # 1, если сайт стоит за обратным прокси (иначе у всех будет один IP)
COOKIE_SECURE = os.environ.get("COOKIE_SECURE") == "1"   # 1 на боевом сайте с https
APP_TZ = os.environ.get("APP_TZ", "Asia/Almaty")         # в каком часовом поясе показывать время
SESSION_MINUTES = 30                                     # сколько живёт вход модератора (отсчёт от последнего действия)


def load_secret_key() -> str:
    """Ключ подписи cookie-сессии: из переменной SECRET_KEY или из файла instance/secret.key (создаётся один раз)."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = INSTANCE_DIR / "secret.key"
    if not path.exists():
        INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


def load_password_hash() -> str:
    """ГДЕ ХРАНИТСЯ ПАРОЛЬ МОДЕРАТОРА.

    Сам пароль нигде не лежит — только его хеш (необратимая «подпись» пароля):
      1) переменная окружения MODERATOR_PASSWORD_HASH (удобно для хостингов), или
      2) файл instance/moderator_password.hash (создаёт make_password_hash.py; папка instance/ в .gitignore).
    Если не задано ни то, ни другое — вход модератора отключён.
    """
    if os.environ.get("MODERATOR_PASSWORD_HASH"):
        return os.environ["MODERATOR_PASSWORD_HASH"].strip()
    path = INSTANCE_DIR / "moderator_password.hash"
    return path.read_text().strip() if path.exists() else ""
