"""Бизнес-логика обращений: коды, проверка формы, создание, смена статуса.

Здесь нет ничего про HTTP и страницы — только правила сервиса. Маршруты живут в app.py.
"""
import re
import secrets

import community
import config
import db
import security
from school_map import SCHOOL_ROOM_FLOORS

# Алфавит кода: без 0/O, 1/I/L — их легко перепутать при переписывании с экрана. Осталось 31 символ.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LEN = 8  # 31**8 ≈ 8.5 · 10^11 вариантов — код нельзя угадать перебором

# Ученик на телефоне может случайно оставить русскую раскладку: А/В/Е/К/М/Н/Р/С/Т/Х выглядят как латинские.
_CYRILLIC_TWINS = str.maketrans("АВЕКМНРСТХ", "ABEKMHPCTX")
_SCHOOL_ROOM_NUMBER = re.compile(
    r"(?:(?:кабинет|каб\.)\s*)?(?:№\s*)?([0-9]+(?:\s*/\s*[0-9]+)?)", re.IGNORECASE,
)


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

def school_floor(raw: str):
    if 1 <= len(raw) <= 2 and raw.isascii() and raw.isdigit():
        floor = int(raw)
        if 1 <= floor <= config.SCHOOL_FLOOR_MAX:
            return floor
    return None


def school_room_error(rooms: str, floor: int | None) -> str | None:
    for entry in rooms.split(","):
        match = _SCHOOL_ROOM_NUMBER.fullmatch(entry.strip())
        if match is None:
            continue
        number = "".join(match[1].split())
        listed_floor = SCHOOL_ROOM_FLOORS.get(number)
        if listed_floor is None:
            label = f"Кабинета № {number}" if len(number) <= 16 else "Кабинета с таким номером"
            return f"{label} нет на карте школы. Проверьте номер или укажите название помещения."
        if floor is not None and floor != listed_floor:
            return f"Кабинет № {number} указан на {listed_floor}-м этаже. Выберите этот этаж."
    return None


def clean_form(form):
    """Проверяет форму обращения. Возвращает (чистые данные, словарь ошибок)."""
    category = form.get("category", "")
    room = form.get("room", "").strip()
    # Браузер отправляет перенос строки как \r\n (2 символа), а в счётчике он считается за 1.
    text = form.get("text", "").replace("\r\n", "\n").replace("\r", "\n").strip()

    dormitory, public_text, errors = community.clean_submission(form)
    if dormitory is not None:
        category = "other"
    elif category not in config.CATEGORIES:
        errors["category"] = "Выберите категорию."
    if not text:
        errors["text"] = "Напишите, что случилось."
    elif len(text) > config.TEXT_MAX:
        errors["text"] = f"Слишком длинный текст: {len(text)} из {config.TEXT_MAX} символов."
    is_school = form.get("place", "school") == "school"
    raw_floor = form.get("school_floor", "").strip() if is_school else ""
    floor = school_floor(raw_floor)
    if raw_floor and floor is None:
        errors["school_floor"] = "Введите номер этажа."
    room_limit = config.SCHOOL_ROOMS_MAX if is_school else config.DORMITORY_ROOMS_MAX
    if len(room) > room_limit or "\x00" in room or "\r" in room or "\n" in room:
        errors["room"] = f"Укажите помещения в одной строке до {room_limit} символов."
    elif is_school and (message := school_room_error(room, floor)):
        errors["room"] = message
    if floor is not None:
        room = f"{floor}-й этаж · {room}" if room else f"{floor}-й этаж"
    return {"category": category, "room": room or None, "text": text,
            "dormitory": dormitory, "public_text": public_text}, errors


def create_ticket(conn, *, device_hash: str, ip: str, category: str, room, text: str,
                  dormitory=None, public_text=None) -> tuple[str, int]:
    """Проверяет лимиты и создаёт обращение. Возвращает код и ID записи."""
    with db.tx(conn):  # проверка лимита и запись — одна неделимая операция
        security.check(conn, "submit_device", device_hash, config.DEVICE_LIMIT, config.SUBMIT_WINDOW)
        security.check(conn, "submit_ip", ip, config.IP_LIMIT, config.SUBMIT_WINDOW)

        ts = db.now()
        for _ in range(5):
            code = new_code()
            # При совпадении кодов RETURNING не отдаст строку, и мы сгенерируем новый код.
            row = conn.execute(
                "INSERT INTO tickets (code, category, room, text, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (code) DO NOTHING RETURNING id",
                (code, category, room, text, ts, ts),
            ).fetchone()
            if row is not None:
                break
        else:
            raise RuntimeError("не удалось подобрать уникальный код")

        community.record_submission(conn, row[0], dormitory, public_text, ts)
        security.record(conn, "submit_device", device_hash)
        security.record(conn, "submit_ip", ip)
    return code, row[0]


_TICKET_DETAILS = """
SELECT t.*, d.floor AS dorm_floor, d.topic AS dorm_topic,
       p.id AS discussion_id, p.state AS discussion_state
FROM tickets AS t
LEFT JOIN dormitory_details AS d ON d.ticket_id = t.id
LEFT JOIN public_posts AS p ON p.ticket_id = t.id
"""


def _ticket_select(conn):
    if db.community_ready(conn):
        return _TICKET_DETAILS
    return """
SELECT t.*, NULL AS dorm_floor, NULL AS dorm_topic, NULL AS discussion_id, NULL AS discussion_state
FROM tickets AS t
"""


def get_by_code(conn, code: str):
    return conn.execute(_ticket_select(conn) + " WHERE t.code = ?", (code,)).fetchone()


# ---------------------------------------------------------------- модератор

def get_by_id(conn, ticket_id: int):
    return conn.execute(_ticket_select(conn) + " WHERE t.id = ?", (ticket_id,)).fetchone()


def list_tickets(conn, status: str = "", page: int = 1):
    """Одна страница обращений (config.PAGE_SIZE штук), свежие сначала. Страницы нумеруются с 1."""
    sql = _ticket_select(conn)
    args = ()
    if status:
        sql += " WHERE t.status = ?"
        args = (status,)
    sql += " ORDER BY t.created_at DESC, t.id DESC LIMIT ? OFFSET ?"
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
        row = conn.execute("SELECT status, version, reject_reason FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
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
