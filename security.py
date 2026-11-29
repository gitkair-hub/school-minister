"""Защита сервиса: лимиты запросов, пароль модератора, CSRF-токены.

Всё, что здесь проверяется, проверяется на СЕРВЕРЕ — браузеру ученика никто не верит.
"""
import hashlib
import hmac
import secrets
from functools import wraps

from flask import abort, redirect, session, url_for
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

    Лимит считается по таблице rate_events в базе, а не по cookie или localStorage:
    поэтому его нельзя обойти, подменив что-то в браузере.
    """
    rows = conn.execute(
        "SELECT ts FROM rate_events WHERE kind = ? AND key = ? AND ts > ? ORDER BY ts",
        (kind, key, db.now() - window),
    ).fetchall()
    if len(rows) >= limit:
        # слот освободится, когда «выпадет» из окна достаточно старых событий
        free_at = rows[len(rows) - limit]["ts"] + window
        raise RateLimited(max(1, free_at - db.now()))


def record(conn, kind: str, key: str) -> None:
    """Записывает событие и заодно чистит записи старше суток."""
    conn.execute("INSERT INTO rate_events (kind, key, ts) VALUES (?, ?, ?)", (kind, key, db.now()))
    conn.execute("DELETE FROM rate_events WHERE ts < ?", (db.now() - 24 * 3600,))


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
