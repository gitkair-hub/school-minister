"""Защита сервиса: лимиты запросов, пароль модератора, CSRF-токены.

Всё, что здесь проверяется, проверяется на СЕРВЕРЕ — браузеру ученика никто не верит.
"""
import hashlib
import hmac
import secrets
from functools import wraps

from flask import abort, current_app, redirect, session, url_for
from itsdangerous import BadData, URLSafeTimedSerializer
from werkzeug.security import check_password_hash

import config
import db


class RateLimited(Exception):
    """Превышен лимит. retry_after — через сколько секунд можно пробовать снова."""

    def __init__(self, retry_after: int):
        super().__init__(retry_after)
        self.retry_after = retry_after


# ---------------------------------------------------------------- лимиты

def check(conn, kind: str, key: str, limit: int, window: int) -> None:
    """Бросает RateLimited, если за последние `window` секунд событий вида kind/key уже >= limit.

    События считаются по ключу в таблице rate_events. Для отправки отдельно
    проверяются ключ браузера и общий лимит по IP.
    """
    rows = conn.execute(
        "SELECT ts FROM rate_events WHERE kind = ? AND key = ? AND ts > ? ORDER BY ts",
        (kind, key, db.now() - window),
    ).fetchall()
    if len(rows) >= limit:
        # слот освободится, когда «выпадет» из окна достаточно старых событий
        free_at = rows[len(rows) - limit]["ts"] + window
        raise RateLimited(max(1, free_at - db.now()))


def _cleanup(conn) -> None:
    """Удаляет записи старше суток. Не на каждый запрос, а примерно на каждый двадцатый: так базе легче."""
    if secrets.randbelow(20) == 0:
        conn.execute("DELETE FROM rate_events WHERE ts < ?", (db.now() - 24 * 3600,))


def record(conn, kind: str, key: str) -> None:
    """Записывает событие (изредка заодно чистит старые записи)."""
    conn.execute("INSERT INTO rate_events (kind, key, ts) VALUES (?, ?, ?)", (kind, key, db.now()))
    _cleanup(conn)


# ---------------------------------------------------------------- неверные пароли и коды: устройство + IP
# Основной лимит считается на УСТРОЙСТВО (cookie): один ученик не может закрыть вход или проверку всей школе.
# Запасной, более высокий лимит — на IP: иначе очистка cookie каждый раз давала бы «новое устройство».

def check_attempts(conn, kind: str, device: str, ip: str, device_limit: int, ip_limit: int, window: int) -> None:
    """Бросает RateLimited, если исчерпан лимит устройства или запасной лимит IP."""
    check(conn, kind, device, device_limit, window)
    check(conn, kind + "_ip", ip, ip_limit, window)


def record_failure(conn, kind: str, device: str, ip: str) -> None:
    record(conn, kind, device)
    record(conn, kind + "_ip", ip)


def _record_id(conn, kind: str, key: str) -> int:
    cur = conn.execute(
        "INSERT INTO rate_events (kind, key, ts) VALUES (?, ?, ?) RETURNING id", (kind, key, db.now())
    )
    return cur.fetchall()[0][0]


def reserve_attempt(conn, kind: str, device: str, ip: str, device_limit: int, ip_limit: int, window: int) -> list:
    """Проверяет лимит и СРАЗУ занимает попытку — одной неделимой операцией.

    Зачем так: при «проверить, потом записать неудачу» сто параллельных запросов успевали бы все пройти
    проверку до первой записи. Здесь они выстраиваются в очередь, и сверх лимита не пройдёт ни один.
    Если попытка оказалась удачной (пароль верный), её надо вернуть: refund_attempt(conn, ids).
    """
    with db.tx(conn):
        check_attempts(conn, kind, device, ip, device_limit, ip_limit, window)
        ids = [_record_id(conn, kind, device), _record_id(conn, kind + "_ip", ip)]
        _cleanup(conn)
    return ids


def refund_attempt(conn, ids) -> None:
    """Возвращает занятые попытки (удачный вход не должен расходовать лимит неверных паролей)."""
    for event_id in ids:
        conn.execute("DELETE FROM rate_events WHERE id = ?", (event_id,))


def new_device_token() -> str:
    return secrets.token_urlsafe(24)


def device_key(token: str) -> str:
    """В базе хранится не сам токен устройства, а его хеш."""
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- модератор

def password_configured() -> bool:
    return bool(config.load_password_hash())


def check_moderator_password(password: str) -> bool:
    """Сравнивает введённый пароль с хешем из config.load_password_hash()."""
    stored = config.load_password_hash()
    return bool(stored) and check_password_hash(stored, password)


def mod_required(view):
    """Декоратор: без входа модератора страница недоступна."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("mod"):
            return redirect(url_for("moderator_login"))
        return view(*args, **kwargs)

    return wrapper


# ---------------------------------------------------------------- CSRF

def csrf_token() -> str:
    """Случайная строка, привязанная к сессии. Лежит в скрытом поле каждой формы."""
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(16)
    return session["csrf"]


def verify_csrf(sent: str) -> None:
    """Чужой сайт не знает токен вашей сессии, поэтому не сможет отправить форму от вашего имени."""
    expected = session.get("csrf")
    if not expected or not hmac.compare_digest(sent.encode(), expected.encode()):
        abort(400)


# ---------------------------------------------------------------- квитанция об отправке

def _receipt_signer(browser_token: str):
    # Токен формы привязывает ссылку к сессии браузера. В URL попадает ID с подписью.
    return URLSafeTimedSerializer(current_app.secret_key, salt=f"submission-receipt:{browser_token}")


def sign_receipt(ticket_id: int) -> str:
    return _receipt_signer(session["csrf"]).dumps(ticket_id)


def receipt_ticket_id(token: str) -> int | None:
    browser_token = session.get("csrf")
    if not browser_token:
        return None
    try:
        return _receipt_signer(browser_token).loads(token, max_age=15 * 60)
    except BadData:
        return None
