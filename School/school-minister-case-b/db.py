"""База данных: PostgreSQL в Supabase (боевой сайт) или SQLite (локальный запуск и тесты).

Какая база используется, решает переменная DATABASE_URL (см. config.py):
  задана  -> PostgreSQL (Supabase);
  пустая  -> локальный файл SQLite instance/appeals.db.

Остальной код (tickets.py, security.py, app.py) об этом ничего не знает: он пишет SQL с «?» и
получает строки, к которым можно обращаться и по имени колонки (row["status"]), и по номеру (row[0]).
"""
import sqlite3
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from flask import g

import config

USE_PG = bool(config.DATABASE_URL)

if USE_PG:
    import psycopg

    # Ошибка нарушения ограничений базы (CHECK, UNIQUE и т.п.) — для любой из двух баз.
    IntegrityError = (sqlite3.IntegrityError, psycopg.IntegrityError)
else:
    IntegrityError = sqlite3.IntegrityError

# Любой номер: все записи «проверить -> записать» в PostgreSQL выстраиваются в очередь через этот замок.
_ADVISORY_LOCK_ID = 7355608


def _in(values) -> str:
    return ",".join(f"'{v}'" for v in values)


def schema(pg: bool) -> str:
    """SQL-схема. CHECK-условия — «второй замок»: даже если в коде приложения будет ошибка,
    база не даст записать неверную категорию, статус или отклонение без причины."""
    pk = "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    big = "BIGINT" if pg else "INTEGER"  # unix-секунды; в PostgreSQL INTEGER закончится в 2038 году
    sql = f"""
CREATE TABLE IF NOT EXISTS tickets (
    id            {pk},
    code          TEXT    NOT NULL UNIQUE,
    category      TEXT    NOT NULL CHECK (category IN ({_in(config.CATEGORIES)})),
    room          TEXT,
    text          TEXT    NOT NULL CHECK (length(text) BETWEEN 1 AND {config.TEXT_MAX}),
    status        TEXT    NOT NULL DEFAULT 'new' CHECK (status IN ({_in(config.STATUSES)})),
    reply         TEXT,
    reject_reason TEXT,
    version       INTEGER NOT NULL DEFAULT 1,
    created_at    {big} NOT NULL,
    updated_at    {big} NOT NULL,
    CHECK (status != 'rejected' OR length(coalesce(reject_reason, '')) > 0)
);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status, created_at);

-- Журнал событий для лимитов: «устройство X отправило обращение в момент ts» и т.п.
CREATE TABLE IF NOT EXISTS rate_events (
    id   {pk},
    kind TEXT   NOT NULL,
    key  TEXT   NOT NULL,
    ts   {big} NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_events ON rate_events(kind, key, ts);

CREATE TABLE IF NOT EXISTS dormitory_details (
    ticket_id {big} PRIMARY KEY REFERENCES tickets(id) ON DELETE CASCADE,
    floor     INTEGER CHECK (floor BETWEEN 1 AND 3),
    topic     TEXT NOT NULL CHECK (topic IN ({_in(config.DORMITORY_TOPICS)}))
);
CREATE TABLE IF NOT EXISTS public_posts (
    id           {pk},
    ticket_id    {big} NOT NULL UNIQUE REFERENCES tickets(id) ON DELETE CASCADE,
    public_text  TEXT NOT NULL CHECK (length(public_text) BETWEEN 1 AND {config.PUBLIC_TEXT_MAX}),
    state        TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ({_in(config.COMMUNITY_STATES)})),
    created_at   {big} NOT NULL,
    published_at {big}
);
CREATE INDEX IF NOT EXISTS idx_public_posts_state_date ON public_posts(state, published_at DESC, id DESC);
CREATE TABLE IF NOT EXISTS public_comments (
    id         {pk},
    post_id    {big} NOT NULL REFERENCES public_posts(id) ON DELETE CASCADE,
    text       TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND {config.COMMENT_MAX}),
    state      TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ({_in(config.COMMUNITY_STATES)})),
    created_at {big} NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_public_comments_post_state ON public_comments(post_id, state, id);
CREATE INDEX IF NOT EXISTS idx_public_comments_state_id ON public_comments(state, id);
"""
    if pg:
        # В Supabase таблицы схемы public доступны из интернета через Data API по публичному ключу anon.
        # Здесь лежат обращения учеников, поэтому: включаем RLS без единой политики (= доступа нет)
        # и забираем права у ролей anon/authenticated. Наш сервер ходит напрямую под ролью postgres —
        # ему это не мешает.
        sql += """
ALTER TABLE tickets ENABLE ROW LEVEL SECURITY;
ALTER TABLE rate_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE dormitory_details ENABLE ROW LEVEL SECURITY;
ALTER TABLE public_posts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public_comments ENABLE ROW LEVEL SECURITY;
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON TABLE tickets, rate_events, dormitory_details, public_posts, public_comments FROM %I', r);
    END IF;
  END LOOP;
END $$;
"""
    return sql


def now() -> int:
    """Текущее время (unix-секунды). Вынесено в функцию, чтобы тесты могли «перемотать» время."""
    return int(time.time())


# ---------------------------------------------------------------- PostgreSQL (Supabase)

class Row(dict):
    """Строка результата: доступ по имени (row["status"], в шаблонах t.status) и по номеру (row[0])."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)

    def __iter__(self):  # как у sqlite3.Row: перебор и распаковка идут по значениям, а не по именам колонок
        return iter(self.values())


def _row_factory(cursor):
    names = [c.name for c in (cursor.description or [])]
    return lambda values: Row(zip(names, values))


class PgConn:
    """Тонкая обёртка над подключением psycopg, чтобы остальной код писал SQL так же, как для SQLite."""

    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql, params=None):
        if params is None:
            return self.raw.execute(sql)  # без параметров — «как есть» (так выполняется и схема)
        return self.raw.execute(sql.replace("?", "%s"), params)

    def close(self):
        self.raw.close()


def _connect_pg() -> PgConn:
    extra = {} if "sslmode=" in config.DATABASE_URL else {"sslmode": "require"}  # Supabase принимает только SSL
    raw = psycopg.connect(
        config.DATABASE_URL,
        autocommit=True,         # транзакциями управляем сами (см. tx ниже)
        row_factory=_row_factory,
        prepare_threshold=None,  # нужно для пулера Supabase в режиме transaction (порт 6543)
        connect_timeout=10,
        **extra,
    )
    return PgConn(raw)


# ---------------------------------------------------------------- SQLite

def _connect_sqlite(path=None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: транзакциями управляем сами (см. tx ниже)
    conn = sqlite3.connect(path, isolation_level=None, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")   # читатели не блокируют писателя
    conn.execute("PRAGMA busy_timeout=5000")  # если база занята — ждать до 5 секунд, а не падать
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ---------------------------------------------------------------- общий интерфейс

def connect(path=None):
    if USE_PG and path is None:
        return _connect_pg()
    return _connect_sqlite(path)


def init_db() -> None:
    """Создаёт таблицы, если их ещё нет. Безопасно вызывать сколько угодно раз."""
    conn = connect()
    try:
        if USE_PG:
            with tx(conn):  # внутри tx — под замком, поэтому несколько процессов не подерутся за создание таблиц
                conn.execute(schema(True))
        else:
            conn.executescript(schema(False))
    finally:
        conn.close()


def community_ready(conn) -> bool:
    """Проверка для PostgreSQL, где схему обновляет владелец базы."""
    if not isinstance(conn, PgConn):
        return True
    return conn.execute("""
        SELECT COALESCE(bool_and(
            has_table_privilege(relation_oid, 'SELECT')
            AND has_table_privilege(relation_oid, 'INSERT')
            AND (NOT can_moderate OR has_table_privilege(relation_oid, 'UPDATE'))
            AND relation_oid IS NOT NULL
        ), false)
        FROM (VALUES
            (to_regclass('dormitory_details'), false),
            (to_regclass('public_posts'), true),
            (to_regclass('public_comments'), true)
        ) AS community_tables(relation_oid, can_moderate)
    """).fetchone()[0]


@contextmanager
def tx(conn):
    """Транзакция «всё или ничего».

    SQLite: BEGIN IMMEDIATE сразу занимает базу на запись.
    PostgreSQL: обычная транзакция + advisory-замок на её время.
    В обоих случаях два запроса, которые одновременно делают «проверить -> записать»,
    выстраиваются в очередь и не могут проскочить оба.
    """
    if isinstance(conn, PgConn):
        with conn.raw.transaction():  # при исключении — автоматический ROLLBACK
            conn.raw.execute("SELECT pg_advisory_xact_lock(%s)", (_ADVISORY_LOCK_ID,))
            yield
        return

    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def get():
    """Подключение на время одного HTTP-запроса (закрывается в app.py)."""
    if "db" not in g:
        g.db = connect()
    return g.db


def close(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def describe() -> str:
    return "Supabase (PostgreSQL)" if USE_PG else f"SQLite: {config.DB_PATH}"


if __name__ == "__main__":
    # python db.py        — создать таблицы в текущей базе
    # python db.py --sql  — напечатать SQL для Supabase (можно вставить в SQL Editor вручную)
    if "--sql" in sys.argv:
        print(schema(True))
    else:
        init_db()
        print("Таблицы готовы. База:", describe())
