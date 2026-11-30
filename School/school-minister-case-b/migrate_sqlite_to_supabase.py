"""Переносит обращения из старой локальной базы (instance/appeals.db) в Supabase.

Запуск (в .env или в окружении должен быть DATABASE_URL от Supabase):
    python migrate_sqlite_to_supabase.py              # без тестовых обращений TEST-XXXX из seed.py
    python migrate_sqlite_to_supabase.py --with-test  # вместе с ними

Безопасно запускать повторно: обращения с уже существующим кодом пропускаются.
Журнал лимитов (rate_events) не переносится — он нужен только на сутки.
"""
import sqlite3
import sys

import config
import db

if not db.USE_PG:
    sys.exit("DATABASE_URL не задан — переносить некуда. Укажите строку подключения Supabase в .env.")
if not config.DB_PATH.exists():
    sys.exit(f"Старая база не найдена: {config.DB_PATH}")

source = sqlite3.connect(config.DB_PATH)
source.row_factory = sqlite3.Row
rows = source.execute("SELECT * FROM tickets ORDER BY id").fetchall()
source.close()

if "--with-test" not in sys.argv:
    rows = [r for r in rows if not r["code"].startswith("TEST-")]

db.init_db()
target = db.connect()
added = 0
try:
    with db.tx(target):  # всё или ничего
        for r in rows:
            cur = target.execute(
                "INSERT INTO tickets (code, category, room, text, status, reply, reject_reason, "
                "version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (code) DO NOTHING",
                (r["code"], r["category"], r["room"], r["text"], r["status"], r["reply"],
                 r["reject_reason"], r["version"], r["created_at"], r["updated_at"]),
            )
            added += cur.rowcount
finally:
    target.close()

print(f"Найдено в старой базе: {len(rows)}, перенесено в Supabase: {added}, уже были там: {len(rows) - added}.")
