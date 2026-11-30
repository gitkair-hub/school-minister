"""Раздел общежития и публичные обсуждения с предварительной модерацией."""

import config
import db
import security


class Missing(Exception):
    """Публикация или комментарий уже недоступны."""


class Stale(Exception):
    """Запись успели проверить в другой вкладке."""


def clean_text(raw: str) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n").strip()


def clean_submission(form):
    """Отдельные поля общежития и отдельный текст, который автор предлагает опубликовать."""
    errors = {}
    place = form.get("place", "school")
    dormitory = None
    if place == "dormitory":
        raw_floor = form.get("floor", "")
        floors = {str(floor): floor for floor in config.DORMITORY_FLOORS}
        if raw_floor and raw_floor not in floors:
            errors["floor"] = "Выберите этаж общежития."
        topic = form.get("dorm_topic") or "other"
        if topic not in config.DORMITORY_TOPICS:
            errors["dorm_topic"] = "Выберите тему общежития."
        dormitory = (floors.get(raw_floor), topic)
    elif place != "school":
        errors["place"] = "Выберите школу или общежитие."

    public_text = None
    if form.get("share_public") == "1":
        public_text = clean_text(form.get("public_text", ""))
        if not public_text:
            errors["public_text"] = "Напишите отдельный текст для общего обсуждения."
        elif len(public_text) > config.PUBLIC_TEXT_MAX or "\x00" in public_text:
            errors["public_text"] = f"Введите обычный текст до {config.PUBLIC_TEXT_MAX} символов."
    return dormitory, public_text, errors


def record_submission(conn, ticket_id: int, dormitory, public_text, created_at: int) -> None:
    """Вызывается из транзакции создания обращения."""
    if dormitory is not None:
        floor, topic = dormitory
        conn.execute("INSERT INTO dormitory_details (ticket_id, floor, topic) VALUES (?, ?, ?)",
                     (ticket_id, floor, topic))
    if public_text is not None:
        conn.execute("INSERT INTO public_posts (ticket_id, public_text, created_at) VALUES (?, ?, ?)",
                     (ticket_id, public_text, created_at))


_PUBLIC_POST_FIELDS = """
SELECT p.id, p.public_text, p.published_at, t.category, t.status,
       d.ticket_id IS NOT NULL AS in_dormitory, d.topic AS dorm_topic
FROM public_posts AS p
JOIN tickets AS t ON t.id = p.ticket_id
LEFT JOIN dormitory_details AS d ON d.ticket_id = t.id
"""


def _page(conn, query: str, params: tuple, page: int):
    size = config.COMMUNITY_PAGE_SIZE
    rows = conn.execute(query + " LIMIT ? OFFSET ?", (*params, size + 1, (page - 1) * size)).fetchall()
    return rows[:size], len(rows) > size


def list_public_posts(conn, area: str, page: int):
    query = _PUBLIC_POST_FIELDS + " WHERE p.state = 'published'"
    if area == "dormitory":
        query += " AND d.ticket_id IS NOT NULL"
    elif area == "school":
        query += " AND d.ticket_id IS NULL"
    return _page(conn, query + " ORDER BY p.published_at DESC, p.id DESC", (), page)


def get_public_post(conn, post_id: int):
    return conn.execute(_PUBLIC_POST_FIELDS + " WHERE p.id = ? AND p.state = 'published'",
                        (post_id,)).fetchone()


def list_public_comments(conn, post_id: int, page: int):
    query = """
        SELECT c.text, c.created_at
        FROM public_comments AS c JOIN public_posts AS p ON p.id = c.post_id
        WHERE p.id = ? AND p.state = 'published' AND c.state = 'published'
        ORDER BY c.id DESC
    """
    return _page(conn, query, (post_id,), page)


def add_comment(conn, post_id: int, text: str, *, device_key: str, ip: str) -> None:
    with db.tx(conn):
        if get_public_post(conn, post_id) is None:
            raise Missing
        security.check_attempts(conn, "community_comment", device_key, ip,
                                config.COMMENT_LIMIT, config.COMMENT_IP_LIMIT, config.COMMENT_WINDOW)
        conn.execute("INSERT INTO public_comments (post_id, text, created_at) VALUES (?, ?, ?)",
                     (post_id, text, db.now()))
        security.record(conn, "community_comment", device_key)
        security.record(conn, "community_comment_ip", ip)


def moderation_queue(conn, kind: str, state: str, page: int):
    if kind == "comments":
        query = """
            SELECT c.id, c.text, c.state, c.created_at, p.public_text AS context
            FROM public_comments AS c JOIN public_posts AS p ON p.id = c.post_id
            WHERE c.state = ? ORDER BY c.id DESC
        """
    else:
        query = """
            SELECT id, public_text AS text, state, created_at, NULL AS context
            FROM public_posts WHERE state = ? ORDER BY id DESC
        """
    return _page(conn, query, (state,), page)


def moderate(conn, kind: str, item_id: int, expected: str, new_state: str) -> None:
    table = "public_comments" if kind == "comments" else "public_posts"
    with db.tx(conn):
        row = conn.execute(f"SELECT state FROM {table} WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise Missing
        if row["state"] != expected:
            raise Stale
        if kind == "posts" and new_state == "published":
            conn.execute("UPDATE public_posts SET state = ?, published_at = COALESCE(published_at, ?) WHERE id = ?",
                         (new_state, db.now(), item_id))
        else:
            conn.execute(f"UPDATE {table} SET state = ? WHERE id = ?", (new_state, item_id))
