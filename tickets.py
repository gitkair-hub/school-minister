"""Бизнес-логика обращений: коды, проверка формы, создание, смена статуса.

Здесь нет ничего про HTTP и страницы — только правила сервиса. Маршруты живут в app.py.
"""
import secrets

import config
import db
import security

# Алфавит кода: без 0/O, 1/I/L — их легко перепутать при переписывании с экрана. Осталось 31 символ.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LEN = 8  # 31**8 ≈ 8.5 · 10^11 вариантов — код нельзя угадать перебором

# Ученик на телефоне может случайно оставить русскую раскладку: А/В/Е/К/М/Н/Р/С/Т/Х выглядят как латинские.
_CYRILLIC_TWINS = str.maketrans("АВЕКМНРСТХ", "ABEKMHPCTX")


class Invalid(Exception):
    """Данные не прошли проверку. Текст исключения можно показать пользователю."""


class Conflict(Exception):
    """Обращение изменили, пока модератор редактировал его (устаревшая версия)."""


class NotFound(Exception):
    pass


# ---------------------------------------------------------------- коды

def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
    return f"{raw[:4]}-{raw[4:]}"


def normalize_code(raw: str):
    """'k7m2 9qxp' / 'К7М2-9QXP' -> 'K7M2-9QXP'. Если это не похоже на код — None."""
    s = raw.upper().translate(_CYRILLIC_TWINS)
    s = "".join(ch for ch in s if ch not in " -")
    if len(s) != CODE_LEN or any(ch not in ALPHABET for ch in s):
        return None
    return f"{s[:4]}-{s[4:]}"


# ---------------------------------------------------------------- обращения учеников

def clean_form(form):
    """Проверяет форму обращения. Возвращает (чистые данные, словарь ошибок)."""
    category = form.get("category", "")
    room = form.get("room", "").strip()
    # Браузер отправляет перенос строки как \r\n (2 символа), а в счётчике он считается за 1.
    text = form.get("text", "").replace("\r\n", "\n").replace("\r", "\n").strip()

    errors = {}
    if category not in config.CATEGORIES:
        errors["category"] = "Выберите категорию."
    if not text:
        errors["text"] = "Напишите, что случилось."
    elif len(text) > config.TEXT_MAX:
        errors["text"] = f"Слишком длинный текст: {len(text)} из {config.TEXT_MAX} символов."
    if len(room) > config.ROOM_MAX:
        errors["room"] = f"Кабинет — не больше {config.ROOM_MAX} символов."
    return {"category": category, "room": room or None, "text": text}, errors


def create_ticket(conn, *, device_hash: str, ip: str, category: str, room, text: str) -> str:
    """Проверяет лимиты и создаёт обращение. Возвращает код. Бросает security.RateLimited."""
    with db.tx(conn):  # проверка лимита и запись — одна неделимая операция
        security.check(conn, "submit_device", device_hash, config.DEVICE_LIMIT, config.SUBMIT_WINDOW)
        security.check(conn, "submit_ip", ip, config.IP_LIMIT, config.SUBMIT_WINDOW)

        ts = db.now()
        for _ in range(5):
            code = new_code()
            # ON CONFLICT DO NOTHING: если такой код уже есть (шанс ничтожен), строка не вставится
            # и rowcount будет 0 — тогда генерируем новый. Работает одинаково в SQLite и PostgreSQL.
            cur = conn.execute(
                "INSERT INTO tickets (code, category, room, text, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (code) DO NOTHING",
                (code, category, room, text, ts, ts),
            )
            if cur.rowcount == 1:
                break
        else:
            raise RuntimeError("не удалось подобрать уникальный код")

        security.record(conn, "submit_device", device_hash)
        security.record(conn, "submit_ip", ip)
    return code


def get_by_code(conn, code: str):
    return conn.execute("SELECT * FROM tickets WHERE code = ?", (code,)).fetchone()


# ---------------------------------------------------------------- модератор

def list_tickets(conn, status: str = "", page: int = 1):
    """Одна страница обращений (config.PAGE_SIZE штук), свежие сначала. Страницы нумеруются с 1."""
    sql = "SELECT * FROM tickets"
    args = ()
    if status:
        sql += " WHERE status = ?"
        args = (status,)
    sql += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
    args += (config.PAGE_SIZE, (max(page, 1) - 1) * config.PAGE_SIZE)
    return conn.execute(sql, args).fetchall()


def counts(conn) -> dict:
    rows = conn.execute("SELECT status, COUNT(*) AS n FROM tickets GROUP BY status").fetchall()
    result = {s: 0 for s in config.STATUSES}
    result.update({r["status"]: r["n"] for r in rows})
    result["all"] = sum(result.values())
    return result


def update_ticket(conn, ticket_id: int, version: int, new_status: str, reply: str, reject_reason: str) -> None:
    """Меняет статус и/или ответ.

    `version` — версия обращения, которую модератор видел на экране. Если за это время кто-то
    другой уже сохранил изменения, версия в базе будет больше, и мы откажем (Conflict),
    а не затрём чужую работу молча. Это называется «оптимистичная блокировка».
    """
    if len(reply) > config.REPLY_MAX:
        raise Invalid(f"Ответ слишком длинный (максимум {config.REPLY_MAX} символов).")
    if len(reject_reason) > config.REASON_MAX:
        raise Invalid(f"Причина слишком длинная (максимум {config.REASON_MAX} символов).")

    with db.tx(conn):
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            raise NotFound
        if row["version"] != version:
            raise Conflict

        status = row["status"]
        reason = row["reject_reason"]
        if new_status and new_status != status:
            if new_status not in config.NEXT_STATUSES[status]:
                raise Invalid(
                    f"Нельзя перевести «{config.STATUSES[status]}» в «{config.STATUSES.get(new_status, new_status)}»."
                )
            if new_status == "rejected":
                if not reject_reason:
                    raise Invalid("При отклонении нужно указать причину.")
                reason = reject_reason
            status = new_status

        # WHERE version = ? — второй, независимый от проверки выше, замок: если версия
        # всё-таки изменилась, UPDATE не заденет ни одной строки.
        cur = conn.execute(
            "UPDATE tickets SET status = ?, reply = ?, reject_reason = ?, "
            "version = version + 1, updated_at = ? WHERE id = ? AND version = ?",
            (status, reply or None, reason, db.now(), ticket_id, version),
        )
        if cur.rowcount != 1:
            raise Conflict
