"""Заполняет базу 10 тестовыми обращениями с разными статусами.

Запуск:  python seed.py
Работает только если таблица обращений пуста — повторный запуск ничего не дублирует.
Коды у тестовых обращений фиксированные (TEST-XXXX), чтобы их можно было ввести на странице статуса.
"""
import config
import db

DAY = 24 * 3600

# (код, категория, кабинет, текст, статус, ответ, причина отклонения, дней назад, версия)
SAMPLES = [
    ("TEST-NEW2", "tech", "305", "В кабинете 305 не работает проектор: лампа мигает и через минуту гаснет.",
     "new", None, None, 0, 1),
    ("TEST-NEW3", "canteen", None, "Можно добавить в столовой вегетарианское блюдо? Многие ребята не едят мясо.",
     "new", None, None, 1, 1),
    ("TEST-NEW4", "idea", None, "Предлагаю поставить в холле коробку для сбора старых батареек на переработку.",
     "new", None, None, 2, 1),
    ("TEST-WRK2", "room", "212", "В кабинете 212 сломана дверца шкафа, стекло шатается и может выпасть.",
     "in_progress", "Передали завхозу, замена стекла запланирована на этой неделе.", None, 3, 2),
    ("TEST-WRK3", "tech", None, "На третьем этаже не работает школьный Wi-Fi.",
     "in_progress", "Инженер проверяет точку доступа.", None, 4, 2),
    ("TEST-WRK4", "other", None, "Где можно найти потерянный пенал? Я забыл его в раздевалке.",
     "in_progress", "Спросите на посту охраны на первом этаже — мы передали им описание.", None, 5, 2),
    ("TEST-DNE2", "canteen", None, "В буфете закончились салфетки.",
     "resolved", "Салфетки добавили. Спасибо, что сообщили!", None, 6, 3),
    ("TEST-DNE3", "tech", "108", "Не работает розетка у последней парты.",
     "resolved", "Розетку отремонтировали.", None, 7, 3),
    ("TEST-REJ2", "idea", None, "Давайте отменим домашние задания на выходные.",
     "rejected", "Предложение можно подать в совет учеников — они обсуждают такие вопросы с учителями.",
     "Режим домашних заданий устанавливает педагогический совет, модератор не может его изменить.", 8, 3),
    ("TEST-REJ3", "other", None, "тест тест тест",
     "rejected", None, "В обращении нет вопроса или предложения.", 9, 3),
]


def seed(conn) -> int:
    """Возвращает, сколько обращений добавлено."""
    if conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] > 0:
        return 0
    now = db.now()
    with db.tx(conn):
        for code, category, room, text, status, reply, reason, days_ago, version in SAMPLES:
            created = now - days_ago * DAY - 3600
            updated = created if status == "new" else created + 1800
            conn.execute(
                "INSERT INTO tickets (code, category, room, text, status, reply, reject_reason, "
                "version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (code, category, room, text, status, reply, reason, version, created, updated),
            )
    return len(SAMPLES)


if __name__ == "__main__":
    db.init_db()
    connection = db.connect()
    added = seed(connection)
    if added:
        print(f"Добавлено тестовых обращений: {added}")
        print("Коды для проверки:", ", ".join(s[0] for s in SAMPLES))
    else:
        print("В базе уже есть обращения — ничего не добавлено.")
    print("База:", db.describe())
