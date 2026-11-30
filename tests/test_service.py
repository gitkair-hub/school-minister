"""Автотесты сервиса. Запуск из корня проекта:  python -m unittest discover -s tests -v

Тесты работают с отдельной временной базой и не трогают настоящие данные.
"""
import os
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

# --- окружение должно быть настроено ДО импорта приложения ---
_TMP = tempfile.mkdtemp()
os.environ["INSTANCE_DIR"] = _TMP
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
# Тесты удаляют все обращения в своей базе, поэтому никогда не берут боевой DATABASE_URL (из окружения или .env):
# по умолчанию — временный SQLite. Чтобы прогнать тесты на PostgreSQL, задайте TEST_DATABASE_URL совсем отдельной базы.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")
PASSWORD = "correct-horse-1"
from werkzeug.security import generate_password_hash  # noqa: E402

os.environ["MODERATOR_PASSWORD_HASH"] = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import seed  # noqa: E402
import security  # noqa: E402
import tickets  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        conn = db.connect()
        conn.execute("DELETE FROM tickets")
        conn.execute("DELETE FROM rate_events")
        conn.close()
        config.IP_LIMIT = 30
        self.client = self.new_client()

    def new_client(self, ip="10.0.0.1"):
        """Новый «браузер» со своими cookie и своим IP."""
        c = app_module.app.test_client()
        c.environ_base["REMOTE_ADDR"] = ip
        with c.session_transaction() as s:
            s["csrf"] = "tok"
        return c

    def post(self, client, url, **data):
        data.setdefault("csrf", "tok")
        return client.post(url, data=data)

    def login(self, client):
        r = self.post(client, "/moderator/login", password=PASSWORD)
        self.assertEqual(r.status_code, 302)
        with client.session_transaction() as s:  # после входа сессия новая — вернём тестовый токен
            s["csrf"] = "tok"

    def make_ticket(self, n=0, **kw):
        conn = db.connect()
        try:
            code, _ = tickets.create_ticket(conn, device_hash=f"dev{n}", ip="9.9.9.9",
                                            category=kw.get("category", "tech"), room=kw.get("room"),
                                            text=kw.get("text", "Не работает проектор"))
            return code
        finally:
            conn.close()

    def ticket(self, code):
        conn = db.connect()
        try:
            return conn.execute("SELECT * FROM tickets WHERE code = ?", (code,)).fetchone()
        finally:
            conn.close()

    def count(self):
        conn = db.connect()
        try:
            return conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        finally:
            conn.close()

    def send(self, client, n=1, **over):
        data = {"category": "tech", "text": "Сломан стул", "room": "305"}
        data.update(over)
        return [self.post(client, "/", **data) for _ in range(n)][-1]


class CodeTests(unittest.TestCase):
    def test_format_and_alphabet(self):
        for _ in range(500):
            code = tickets.new_code()
            self.assertRegex(code, r"^[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}$")
            self.assertTrue(all(ch not in code for ch in "01OIL"))

    def test_normalize(self):
        self.assertEqual(tickets.normalize_code("abek mhpc"), "ABEK-MHPC")
        self.assertEqual(tickets.normalize_code("АВЕК-МНРС"), "ABEK-MHPC")  # русские буквы-двойники
        self.assertIsNone(tickets.normalize_code("ABEK-MHP"))   # короткий
        self.assertIsNone(tickets.normalize_code("ABEK-MHP0"))  # запрещённый символ
        self.assertIsNone(tickets.normalize_code("'; DROP TABLE tickets;--"))


class SubmitTests(Base):
    def test_submit_creates_ticket_and_shows_code(self):
        r = self.send(self.client)
        self.assertEqual(r.status_code, 302)
        location = r.headers["Location"]
        self.assertTrue(location.startswith("/status/sent/"))
        page = self.client.get(location)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Обращение отправлено", html)
        self.assertEqual(self.count(), 1)
        conn = db.connect()
        try:
            row = conn.execute("SELECT * FROM tickets").fetchone()
        finally:
            conn.close()
        self.assertEqual((row["status"], row["room"], row["version"]), ("new", "305", 1))
        self.assertIn(row["code"], html)
        self.assertNotIn(row["code"], location)

    def test_receipt_download_contains_only_code_and_instructions(self):
        result = self.send(self.client, text="Текст только для модератора и автора")
        location = result.headers["Location"]
        response = self.client.get(location + "?download=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/plain")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        receipt = response.get_data(as_text=True)
        self.assertRegex(receipt, r"Код обращения: [2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}")
        self.assertIn("http://localhost/status", receipt)
        self.assertNotIn("Текст только для модератора и автора", receipt)
        other = self.new_client()
        with other.session_transaction() as other_session:
            other_session["csrf"] = "different-browser-token"
        self.assertEqual(other.get(location).status_code, 404)
        self.assertEqual(other.get(location + "?download=1").status_code, 404)
        code = receipt.splitlines()[1].split(": ", 1)[1]
        with mock.patch("itsdangerous.timed.TimestampSigner.get_timestamp", return_value=db.now() + 16 * 60):
            self.assertEqual(self.client.get(location).status_code, 404)
            self.assertEqual(self.post(self.client, "/status", code=code).status_code, 200)

    def test_receipts_for_two_submissions_can_be_opened_in_either_order(self):
        first = self.send(self.client, text="Первая тестовая заявка").headers["Location"]
        second = self.send(self.client, text="Вторая тестовая заявка").headers["Location"]
        self.assertNotEqual(first, second)
        self.assertIn("Вторая тестовая заявка", self.client.get(second).get_data(as_text=True))
        self.assertIn("Первая тестовая заявка", self.client.get(first).get_data(as_text=True))

    def test_validation(self):
        self.assertEqual(self.send(self.client, text="").status_code, 400)
        self.assertEqual(self.send(self.client, text="   ").status_code, 400)
        self.assertEqual(self.send(self.client, text="a" * 1001).status_code, 400)
        self.assertEqual(self.send(self.client, category="hacker").status_code, 400)
        self.assertEqual(self.send(self.client, room="1" * (config.SCHOOL_ROOMS_MAX + 1)).status_code, 400)
        self.assertEqual(self.count(), 0)

    def test_text_exactly_1000_ok_and_crlf_counted_once(self):
        self.assertEqual(self.send(self.client, text="a" * 1000).status_code, 302)
        # в браузере перенос строки = 1 символ, на сервер приходит \r\n — это не должно «съедать» лимит
        self.assertEqual(self.send(self.client, text="x\r\n" * 400).status_code, 302)

    def test_room_is_optional(self):
        r = self.post(self.client, "/", category="idea", text="Идея")
        self.assertEqual(r.status_code, 302)

    def test_xss_is_escaped(self):
        r = self.send(self.client, text="<script>alert(1)</script>")
        html = self.client.get(r.headers["Location"]).get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)


class RateLimitTests(Base):
    def test_fourth_submission_per_device_is_blocked(self):
        for _ in range(3):
            self.assertEqual(self.send(self.client).status_code, 302)
        r = self.send(self.client, text="Четвёртое обращение")
        self.assertEqual(r.status_code, 429)
        self.assertIn("Четвёртое обращение", r.get_data(as_text=True))  # текст не потерян
        self.assertEqual(self.count(), 3)

    def test_limit_expires_after_an_hour(self):
        for _ in range(3):
            self.send(self.client)
        self.assertEqual(self.send(self.client).status_code, 429)
        real = db.now
        db.now = lambda: real() + 3601
        try:
            self.assertEqual(self.send(self.client).status_code, 302)
        finally:
            db.now = real

    def test_other_device_is_not_affected(self):
        for _ in range(3):
            self.send(self.client)
        other = self.new_client(ip="10.0.0.2")
        self.assertEqual(self.send(other).status_code, 302)

    def test_ip_backstop_stops_cookie_clearing(self):
        config.IP_LIMIT = 4
        for _ in range(3):
            self.send(self.client)
        fresh = self.new_client()                      # «очистили cookie» — но IP тот же
        self.assertEqual(self.send(fresh).status_code, 302)
        self.assertEqual(self.send(fresh).status_code, 429)

    def test_limit_survives_forged_device_cookie(self):
        for _ in range(3):
            self.send(self.client)
        c = self.new_client()
        c.set_cookie(app_module.DEVICE_COOKIE, "something-else")
        # другое значение cookie = другое устройство; сервер ничему не верит на слово, но лимит по IP общий
        config.IP_LIMIT = 3
        self.assertEqual(self.send(c).status_code, 429)

    def test_concurrent_requests_cannot_slip_through(self):
        results = []

        def worker():
            conn = db.connect()
            try:
                tickets.create_ticket(conn, device_hash="same-device", ip="8.8.8.8",
                                      category="tech", room=None, text="гонка")
                results.append("ok")
            except security.RateLimited:
                results.append("limited")
            finally:
                conn.close()

        threads = [threading.Thread(target=worker) for _ in range(12)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 3)
        self.assertEqual(results.count("limited"), 9)
        self.assertEqual(self.count(), 3)


class StatusTests(Base):
    def test_status_form_looks_up_code_in_request_body(self):
        code = self.make_ticket(text="Обращение для проверки формы")
        page = self.client.get("/status").get_data(as_text=True)
        self.assertIn('<form method="post" action="/status"', page)
        response = self.post(self.client, "/status", code=code.lower())
        self.assertEqual(response.status_code, 200)
        self.assertIn("Обращение для проверки формы", response.get_data(as_text=True))
        self.assertNotIn("Location", response.headers)

    def test_lookup_is_forgiving_about_format(self):
        conn = db.connect()
        conn.execute("INSERT INTO tickets (code, category, text, created_at, updated_at) "
                     "VALUES ('ABEK-MHPC', 'tech', 'текст', 1, 1)")
        conn.close()
        for raw in ("ABEK-MHPC", "abek mhpc", "АВЕК-МНРС", "  abekmhpc "):
            r = self.client.get("/status", query_string={"code": raw})
            self.assertEqual(r.status_code, 200, raw)
            self.assertIn("ABEK-MHPC", r.get_data(as_text=True))

    def test_unknown_code(self):
        r = self.client.get("/status", query_string={"code": "ZZZZ-ZZZZ"})
        self.assertEqual(r.status_code, 404)
        self.assertIn("не найдено", r.get_data(as_text=True))

    def test_guessing_codes_is_rate_limited(self):
        for i in range(config.LOOKUP_FAIL_LIMIT):
            self.assertEqual(self.client.get("/status", query_string={"code": f"ZZZZ-ZZ{i}2"}).status_code, 404)
        self.assertEqual(self.client.get("/status", query_string={"code": "ZZZZ-ZZZ2"}).status_code, 429)

    def test_empty_status_page(self):
        self.assertEqual(self.client.get("/status").status_code, 200)


class ModeratorTests(Base):
    def test_requires_login(self):
        self.assertEqual(self.client.get("/moderator").status_code, 302)
        code = self.make_ticket()
        tid = self.ticket(code)["id"]
        r = self.post(self.client, f"/moderator/tickets/{tid}", version="1", status="in_progress")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.ticket(code)["status"], "new")

    def test_wrong_and_right_password(self):
        self.assertEqual(self.post(self.client, "/moderator/login", password="nope").status_code, 401)
        self.assertEqual(self.client.get("/moderator").status_code, 302)
        self.login(self.client)
        self.assertEqual(self.client.get("/moderator").status_code, 200)

    def test_login_is_throttled(self):
        for _ in range(config.LOGIN_FAIL_LIMIT):
            self.assertEqual(self.post(self.client, "/moderator/login", password="nope").status_code, 401)
        r = self.post(self.client, "/moderator/login", password=PASSWORD)  # даже верный пароль уже не примут
        self.assertEqual(r.status_code, 429)

    def test_login_disabled_without_configured_password(self):
        old = os.environ.pop("MODERATOR_PASSWORD_HASH")
        try:
            self.assertEqual(self.post(self.client, "/moderator/login", password="").status_code, 401)
            self.assertEqual(self.post(self.client, "/moderator/login", password=PASSWORD).status_code, 401)
        finally:
            os.environ["MODERATOR_PASSWORD_HASH"] = old

    def test_filter_by_status(self):
        seed.seed(db.connect())
        self.login(self.client)
        expected = {"new": 3, "in_progress": 3, "resolved": 2, "rejected": 2}
        for status, n in expected.items():
            html = self.client.get("/moderator", query_string={"status": status}).get_data(as_text=True)
            self.assertEqual(html.count('class="ticket"'), n, status)
        html = self.client.get("/moderator").get_data(as_text=True)
        self.assertEqual(html.count('class="ticket"'), 10)

    def test_status_flow_and_reject_reason(self):
        code = self.make_ticket()
        tid = self.ticket(code)["id"]
        self.login(self.client)
        url = f"/moderator/tickets/{tid}"

        # «новое» нельзя сразу перевести в «решено»
        self.assertEqual(self.post(self.client, url, version="1", status="resolved").status_code, 422)
        self.assertEqual(self.post(self.client, url, version="1", status="rejected",
                                   reject_reason="Дубликат").status_code, 422)
        self.assertEqual(self.ticket(code)["status"], "new")

        self.assertEqual(self.post(self.client, url, version="1", status="in_progress", reply="Принято").status_code, 302)
        row = self.ticket(code)
        self.assertEqual((row["status"], row["reply"], row["version"]), ("in_progress", "Принято", 2))

        # отклонение без причины — нельзя, и ничего не меняется
        r = self.post(self.client, url, version="2", status="rejected", reply="Не получится")
        self.assertEqual(r.status_code, 422)
        self.assertIn("нужно указать причину", r.get_data(as_text=True))
        self.assertIn("Не получится", r.get_data(as_text=True))  # введённый текст не потерян
        self.assertEqual(self.ticket(code)["status"], "in_progress")

        # с причиной — можно; ученик её видит
        r = self.post(self.client, url, version="2", status="rejected", reject_reason="Дубликат", reply="См. другое")
        self.assertEqual(r.status_code, 302)
        public = self.new_client(ip="10.0.0.9").get("/status", query_string={"code": code}).get_data(as_text=True)
        self.assertIn("Отклонено", public)
        self.assertIn("Дубликат", public)
        self.assertIn("См. другое", public)

    def test_final_status_is_final_but_reply_editable(self):
        code = self.make_ticket()
        tid = self.ticket(code)["id"]
        self.login(self.client)
        url = f"/moderator/tickets/{tid}"
        self.post(self.client, url, version="1", status="in_progress")
        self.post(self.client, url, version="2", status="resolved", reply="Готово")
        self.assertEqual(self.post(self.client, url, version="3", status="in_progress").status_code, 422)
        self.assertEqual(self.post(self.client, url, version="3", reply="Готово, спасибо!").status_code, 302)
        self.assertEqual(self.ticket(code)["reply"], "Готово, спасибо!")
        self.assertEqual(self.ticket(code)["status"], "resolved")

    def test_two_moderators_conflict(self):
        code = self.make_ticket()
        tid = self.ticket(code)["id"]
        a, b = self.new_client(ip="10.0.0.3"), self.new_client(ip="10.0.0.4")
        self.login(a)
        self.login(b)
        url = f"/moderator/tickets/{tid}"
        # оба открыли обращение, когда version = 1
        self.assertEqual(self.post(a, url, version="1", status="in_progress", reply="Беру").status_code, 302)
        r = self.post(b, url, version="1", status="in_progress", reply="Reply from B")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Reply from B", r.get_data(as_text=True))   # работа второго не пропала
        row = self.ticket(code)
        self.assertEqual((row["reply"], row["version"]), ("Беру", 2))  # а чужая запись не затёрта

    def test_conflict_preserves_draft_when_ticket_leaves_filter(self):
        code = self.make_ticket()
        tid = self.ticket(code)["id"]
        a, b = self.new_client(), self.new_client()
        self.login(a)
        self.login(b)
        url = f"/moderator/tickets/{tid}"
        self.assertEqual(self.post(a, url, version="1", status="in_progress").status_code, 302)
        self.assertEqual(self.post(a, url, version="2", status="resolved",
                                   reply="Ответ первого модератора").status_code, 302)

        response = self.post(b, url, version="2", status="rejected", back_status="in_progress",
                             reply="Ответ второго модератора", reject_reason="Черновик причины")
        self.assertEqual(response.status_code, 409)
        html = response.get_data(as_text=True)
        self.assertIn(code, html)
        self.assertIn("это обращение уже изменил другой модератор", html)
        self.assertIn("Ответ первого модератора", html)
        self.assertIn("Ответ второго модератора", html)
        self.assertIn("Черновик причины", html)
        self.assertIn('name="version" value="3"', html)
        self.assertIn('href="/moderator?status=in_progress">Вернуться к списку', html)

    def test_csrf_is_required(self):
        self.login(self.client)
        r = self.client.post("/moderator/logout", data={})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/moderator/logout", data={"csrf": "wrong"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/", data={"category": "tech", "text": "x"})
        self.assertEqual(r.status_code, 400)


class CommunityTests(Base):
    def test_school_map_displays_the_selected_floor_and_its_rooms(self):
        for floor, room, name in [(1, 133, "Библиотека"), (2, 201, "Информатика"), (3, 306, "Математика")]:
            with self.subTest(floor=floor):
                campus = self.client.get("/campus", query_string={"floor": floor}).get_data(as_text=True)
                self.assertIn(f'href="/campus?floor={floor}" aria-current="true"', campus)
                self.assertIn(f'Карта школьного корпуса, {floor}-й этаж', campus)
                self.assertIn('class="school-corridor-floor"', campus)
                self.assertIn('class="map-legend map-legend-corridor">Коридоры', campus)
                self.assertIn(f'name="school_floor" value="{floor}"', campus)
                self.assertIn(f'data-map-zone="{room}"', campus)
                self.assertIn(f'name="room" value="{room}"', campus)
                self.assertIn(f'№ {room} · {name}', campus)
                self.assertNotIn(f'data-map-zone="{201 if floor == 1 else 133}"', campus)
        campus = self.client.get("/campus?floor=99").get_data(as_text=True)
        self.assertIn('href="/campus?floor=1" aria-current="true"', campus)

    def test_school_floor_photo_link_and_standalone_svg(self):
        namespace = {"svg": "http://www.w3.org/2000/svg"}
        for floor, number in [(1, "133"), (2, "201"), (3, "306")]:
            with self.subTest(floor=floor):
                image_url = f"/campus/plan/{floor}.svg"
                photo_url = f"/static/school/floor-{floor}.png"
                html = self.client.get(f"/campus?floor={floor}").get_data(as_text=True)
                self.assertIn(f'href="{photo_url}" target="_blank"', html)
                self.assertIn('id="school-photo-dialog"', html)
                self.assertRegex(html, rf'<template>\s*<img src="{photo_url}"')
                self.assertNotIn('class="school-plan-preview"', html)
                self.assertNotIn(f'href="{image_url}"', html)
                with self.client.get(photo_url) as photo:
                    self.assertEqual(photo.status_code, 200)
                    self.assertEqual(photo.mimetype, "image/png")
                image = self.client.get(image_url)
                self.assertEqual(image.status_code, 200)
                self.assertEqual(image.mimetype, "image/svg+xml")
                svg = ET.fromstring(image.data)
                self.assertIn(f"{floor}-й этаж", svg.find("svg:title", namespace).text)
                self.assertIn(number, [element.text for element in svg.findall(".//svg:text", namespace)])
        self.assertEqual(self.client.get("/campus/plan/99.svg").status_code, 404)

    def test_school_form_reports_missing_rooms_and_wrong_floor(self):
        missing = self.send(self.client, place="school", school_floor="2", room="201, № 999")
        self.assertEqual(missing.status_code, 400)
        html = missing.get_data(as_text=True)
        self.assertIn("Кабинета № 999 нет на карте школы.", html)
        self.assertIn('value="201, № 999"', html)
        no_floor = self.send(self.client, place="school", room="кабинет 308")
        self.assertEqual(no_floor.status_code, 400)
        self.assertIn("Кабинета № 308 нет на карте школы.", no_floor.get_data(as_text=True))
        wrong_floor = self.send(self.client, place="school", school_floor="2", room="каб. 133")
        self.assertEqual(wrong_floor.status_code, 400)
        self.assertIn("Кабинет № 133 указан на 1-м этаже.", wrong_floor.get_data(as_text=True))
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.send(self.client, place="school", room="136/1, Библиотека").status_code, 302)

    def test_school_map_prefills_and_saves_multiple_rooms(self):
        form = self.client.get("/", query_string={
            "place": "school", "school_floor": "2", "room": ["201", "202", "201"],
        }).get_data(as_text=True)
        self.assertIn('value="201, 202"', form)
        self.assertIn('name="school_floor" type="number"', form)
        self.assertIn('value="2"', form)
        legacy = self.client.get("/", query_string={
            "place": "school", "school_floor": "1", "room": "Библиотека",
        }).get_data(as_text=True)
        self.assertIn('value="Библиотека"', legacy)
        result = self.send(self.client, place="school", school_floor="2", room="201, 202")
        self.assertEqual(result.status_code, 302)
        self.assertIn("2-й этаж · 201, 202", self.client.get(result.location).get_data(as_text=True))
        self.assertEqual(self.send(self.client, place="school", school_floor="1000").status_code, 400)

    def test_campus_links_to_the_school_and_dormitory_diagrams(self):
        start = self.client.get("/campus").get_data(as_text=True)
        self.assertIn('class="school-map enter"', start)
        self.assertIn('src="/static/nis-uralsk.jpg"', start)
        self.assertIn('href="/dormitory">Общежитие', start)
        floor = self.client.get("/campus?building=dormitory&floor=3", follow_redirects=True)
        self.assertEqual(floor.request.path, "/dormitory")
        floor = floor.get_data(as_text=True)
        self.assertIn('href="/dormitory?floor=3" aria-current="true"', floor)
        self.assertIn('class="floor-plan"', floor)
        self.assertIn("Комната для самоподготовки", floor)
        self.assertIn('action="/#appeal-title"', floor)
        self.assertIn('name="floor" value="3"', floor)
        invalid = self.client.get("/campus?building=dormitory&floor=99")
        self.assertEqual(invalid.location, "/dormitory?floor=1")

    def test_dormitory_map_has_a_diagram_and_photo_on_every_floor(self):
        for level, rooms in config.FLOOR_ROOMS.items():
            with self.subTest(floor=level):
                photo_url = f"/static/dormitory/floor-{level}.png"
                page = self.client.get(f"/dormitory?floor={level}").get_data(as_text=True)
                self.assertIn(f'href="{photo_url}" target="_blank"', page)
                self.assertIn(f"Виртуальная карта общежития, {level}-й этаж", page)
                for number in rooms:
                    self.assertIn(f'data-map-zone="{number}"', page)
                    self.assertIn(f'name="room" value="{number}"', page)
                with self.client.get(photo_url) as photo:
                    self.assertEqual(photo.status_code, 200)
                    self.assertEqual(photo.mimetype, "image/png")

    def test_dormitory_map_prefills_multiple_selected_rooms(self):
        rooms = [str(number) for number in config.FLOOR_ROOMS[2]]
        expected = ", ".join(rooms)
        form = self.client.get("/", query_string={
            "place": "dormitory", "floor": 2, "room": [*reversed(rooms), "19", "52"],
        }).get_data(as_text=True)
        self.assertIn(f'value="{expected}"', form)
        result = self.post(self.client, "/", place="dormitory", floor="2", room=expected,
                           text="Замечание по помещениям этажа.")
        self.assertEqual(result.status_code, 302)
        receipt = self.client.get(result.location).get_data(as_text=True)
        self.assertIn(f"<dt>Помещения</dt><dd>{expected}</dd>", receipt)

    def latest_discussion(self):
        conn = db.connect()
        try:
            return conn.execute("SELECT p.id, t.code FROM public_posts AS p JOIN tickets AS t ON t.id = p.ticket_id "
                                "ORDER BY p.id DESC LIMIT 1").fetchone()
        finally:
            conn.close()

    def approve(self, moderator, kind, item_id, current_state="pending"):
        return self.post(moderator, f"/moderator/discussions/{kind}/{item_id}",
                         current_state=current_state, state="published")

    def test_dormitory_directory_prefills_the_form_and_room_stays_private(self):
        directory = self.client.get("/dormitory").get_data(as_text=True)
        self.assertIn("НИШ Уральска", directory)
        self.assertIn("Прачечная", directory)
        upper_floor = self.client.get("/dormitory?floor=2").get_data(as_text=True)
        self.assertIn('href="/dormitory?floor=2" aria-current="true"', upper_floor)
        self.assertIn("Комната для самоподготовки", upper_floor)
        self.assertIn("№ 33", upper_floor)
        self.assertNotIn("№ 52", upper_floor)
        top_floor = self.client.get("/dormitory?floor=3").get_data(as_text=True)
        self.assertIn("№ 52", top_floor)
        self.assertNotIn("№ 33", top_floor)
        self.assertNotIn("Прачечная", upper_floor)
        self.assertIn('name="floor" value="2"', upper_floor)
        form = self.client.get("/?place=dormitory&floor=2").get_data(as_text=True)
        self.assertIn('<option value="dormitory" selected>', form)
        self.assertIn('<option value="2" selected>', form)
        self.assertIn("Другие филиалы НИШ пока недоступны", form)
        self.assertEqual(self.send(self.client, place="dormitory", floor="4").status_code, 400)

        result = self.post(self.client, "/", place="dormitory", floor="2", dorm_topic="water", room="Жилая-Х9",
                           text="В закрытой заявке есть подробности.",
                           share_public="1", public_text="Общая проблема с отоплением.")
        self.assertEqual(result.status_code, 302)
        post = self.latest_discussion()
        before = self.client.get("/discussions").get_data(as_text=True)
        self.assertNotIn("Общая проблема с отоплением", before)
        self.assertEqual(self.client.get(f"/discussions/{post['id']}").status_code, 404)
        receipt = self.client.get(result.headers["Location"]).get_data(as_text=True)
        self.assertIn("Общежитие, 2-й этаж", receipt)
        self.assertIn("Вода и отопление", receipt)
        self.assertNotIn("<dt>Категория</dt>", receipt)
        self.assertIn("Жилая-Х9", receipt)
        self.assertIn("На проверке", receipt)

        mod = self.new_client()
        self.login(mod)
        self.assertEqual(self.approve(mod, "posts", post["id"]).status_code, 303)
        c = self.new_client()
        self.assertNotIn("Общая проблема", c.get("/discussions?area=school").get_data(as_text=True))
        self.assertIn("Общая проблема", c.get("/discussions?area=dormitory").get_data(as_text=True))
        public = c.get(f"/discussions/{post['id']}").get_data(as_text=True)
        self.assertIn("Общая проблема с отоплением", public)
        for private in ("Жилая-Х9", "2-й этаж", "В закрытой заявке", post["code"]):
            self.assertNotIn(private, public)

    def test_school_appeals_work_until_community_schema_is_ready(self):
        with mock.patch.object(db, "community_ready", return_value=False):
            school = self.send(self.client)
            self.assertEqual(school.status_code, 302)
            self.assertEqual(self.client.get(school.location).status_code, 200)
            self.assertEqual(self.client.get("/discussions").status_code, 503)
            draft = self.post(self.client, "/", place="dormitory", floor="3",
                              dorm_topic="quiet", text="Черновик для общежития")
            self.assertEqual(draft.status_code, 503)
            self.assertIn("Черновик для общежития", draft.get_data(as_text=True))
            self.assertEqual(self.count(), 1)

    def test_private_by_default_and_requires_a_separate_public_text(self):
        self.assertEqual(self.send(self.client, public_text="Прислано без согласия").status_code, 302)
        self.assertIsNone(self.latest_discussion())
        response = self.send(self.client, share_public="1", public_text="   ")
        self.assertEqual(response.status_code, 400)
        self.assertIn("отдельный текст", response.get_data(as_text=True))
        self.assertEqual(self.count(), 1)

    def test_anonymous_comments_are_moderated_and_can_be_hidden(self):
        self.send(self.client, share_public="1", public_text="Тема про общую зону")
        post_id = self.latest_discussion()["id"]
        path = f"/discussions/{post_id}"
        mod = self.new_client()
        self.login(mod)
        self.assertEqual(self.approve(mod, "posts", post_id).status_code, 303)
        guest = self.new_client()
        self.assertEqual(guest.get("/moderator/discussions").status_code, 302)
        self.assertEqual(guest.post(f"{path}/comments", data={"comment": "Без токена"}).status_code, 400)
        self.assertEqual(self.post(guest, f"{path}/comments", comment="    ").status_code, 422)
        text = "Можно обсудить удобное время."
        sent = self.post(guest, f"{path}/comments", comment=text)
        self.assertEqual(sent.status_code, 303)
        public = guest.get(sent.headers["Location"]).get_data(as_text=True)
        self.assertIn("Комментарий отправлен на проверку", public)
        self.assertNotIn(text, public)
        queue = mod.get("/moderator/discussions?kind=comments").get_data(as_text=True)
        self.assertIn(text, queue)
        self.assertIn("Тема про общую зону", queue)

        conn = db.connect()
        try:
            comment_id = conn.execute("SELECT id FROM public_comments WHERE post_id = ?", (post_id,)).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(self.approve(mod, "comments", comment_id).status_code, 303)
        self.assertEqual(self.approve(mod, "comments", comment_id).status_code, 409)
        self.assertIn(text, guest.get(path).get_data(as_text=True))
        self.assertEqual(self.post(mod, f"/moderator/discussions/comments/{comment_id}",
                                   current_state="published", state="hidden").status_code, 303)
        self.assertNotIn(text, guest.get(path).get_data(as_text=True))
        self.assertEqual(self.post(mod, f"/moderator/discussions/posts/{post_id}",
                                   current_state="published", state="hidden").status_code, 303)
        self.assertEqual(guest.get(path).status_code, 404)
        self.assertEqual(self.post(guest, f"{path}/comments", comment="Скрытая тема").status_code, 404)

    def test_comment_rate_limit_keeps_the_draft(self):
        self.send(self.client, share_public="1", public_text="Вопрос об учёбе")
        post_id = self.latest_discussion()["id"]
        mod = self.new_client()
        self.login(mod)
        self.approve(mod, "posts", post_id)
        path = f"/discussions/{post_id}/comments"
        guest = self.new_client()
        for index in range(config.COMMENT_LIMIT):
            self.assertEqual(self.post(guest, path, comment=f"Сообщение {index}").status_code, 303)
        result = self.post(guest, path, comment="Последняя попытка")
        self.assertEqual(result.status_code, 429)
        self.assertIn("Последняя попытка", result.get_data(as_text=True))


class DatabaseTests(Base):
    def test_db_refuses_rejection_without_reason(self):
        code = self.make_ticket()
        conn = db.connect()
        with self.assertRaises(db.IntegrityError):
            conn.execute("UPDATE tickets SET status = 'rejected' WHERE code = ?", (code,))
        with self.assertRaises(db.IntegrityError):
            conn.execute("UPDATE tickets SET status = 'hacked' WHERE code = ?", (code,))
        with self.assertRaises(db.IntegrityError):
            conn.execute("UPDATE tickets SET text = ? WHERE code = ?", ("a" * 1001, code))
        conn.close()


class SeedTests(Base):
    def test_ten_samples_with_all_statuses_and_idempotent(self):
        conn = db.connect()
        self.assertEqual(seed.seed(conn), 10)
        self.assertEqual(seed.seed(conn), 0)
        statuses = {r[0] for r in conn.execute("SELECT status FROM tickets")}
        self.assertEqual(statuses, set(config.STATUSES))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 10)
        # все тестовые коды проходят проверку формата, значит их можно ввести на странице статуса
        for (code,) in conn.execute("SELECT code FROM tickets"):
            self.assertEqual(tickets.normalize_code(code), code)
        conn.close()
        r = self.client.get("/status", query_string={"code": "test-rej2"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Причина отклонения", r.get_data(as_text=True))

    def test_seed_fills_missing_demo_tickets_without_changing_existing_rows(self):
        code = self.make_ticket(text="Уже созданное обращение")
        conn = db.connect()
        try:
            self.assertEqual(seed.seed(conn), 10)
            conn.execute("UPDATE tickets SET reply = ? WHERE code = ?", ("Ответ сохранён", "TEST-NEW2"))
            conn.execute("DELETE FROM tickets WHERE code = ?", ("TEST-NEW3",))
            self.assertEqual(seed.seed(conn), 1)
            self.assertEqual(tickets.get_by_code(conn, "TEST-NEW2")["reply"], "Ответ сохранён")
            self.assertEqual(tickets.get_by_code(conn, code)["text"], "Уже созданное обращение")
            self.assertEqual(seed.seed(conn), 0)
        finally:
            conn.close()


class HeadersTests(Base):
    def test_security_headers_and_cookie_flags(self):
        r = self.send(self.client)
        cookie = r.headers.get("Set-Cookie", "")
        self.assertIn("did=", cookie)
        self.assertIn("HttpOnly", cookie)
        page = self.client.get("/")
        self.assertIn("default-src 'self'", page.headers["Content-Security-Policy"])
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertNotIn("<script>", page.get_data(as_text=True).replace('<script src=', ''))  # нет inline-скриптов


class DeviceLockoutTests(Base):
    """Блокировка по устройству: один ученик не закрывает вход и проверку всей школе."""

    def test_password_lock_is_per_device(self):
        for _ in range(config.LOGIN_FAIL_LIMIT):
            self.assertEqual(self.post(self.client, "/moderator/login", password="nope").status_code, 401)
        # это устройство заблокировано, даже верный пароль уже не примут
        self.assertEqual(self.post(self.client, "/moderator/login", password=PASSWORD).status_code, 429)
        moderator = self.new_client()  # тот же IP, но другое устройство
        self.login(moderator)

    def test_code_lookup_lock_is_per_device(self):
        for i in range(config.LOOKUP_FAIL_LIMIT):
            self.assertEqual(self.client.get("/status", query_string={"code": f"ZZZZ-ZZ{i}2"}).status_code, 404)
        self.assertEqual(self.client.get("/status", query_string={"code": "ZZZZ-ZZZ2"}).status_code, 429)
        other = self.new_client()  # тот же IP, другое устройство
        self.assertEqual(other.get("/status", query_string={"code": "ZZZZ-ZZZ2"}).status_code, 404)

    def test_ip_backstop_stops_cookie_clearing(self):
        old = config.LOGIN_IP_FAIL_LIMIT
        config.LOGIN_IP_FAIL_LIMIT = 3
        try:
            for _ in range(3):  # каждый раз «новое устройство» (cookie очищены)
                self.assertEqual(self.post(self.new_client(), "/moderator/login", password="nope").status_code, 401)
            self.assertEqual(self.post(self.new_client(), "/moderator/login", password="nope").status_code, 429)
        finally:
            config.LOGIN_IP_FAIL_LIMIT = old

    def test_successful_logins_do_not_use_up_attempts(self):
        for _ in range(config.LOGIN_FAIL_LIMIT + 2):
            self.login(self.client)


class PaginationTests(Base):
    def test_moderator_can_reach_every_ticket(self):
        old = config.PAGE_SIZE
        config.PAGE_SIZE = 3
        try:
            conn = db.connect()
            for i in range(7):
                conn.execute(
                    "INSERT INTO tickets (code, category, text, created_at, updated_at) VALUES (?, 'tech', 'т', ?, ?)",
                    (f"AAAA-AAA{i + 2}", i + 1, i + 1),
                )
            conn.close()
            self.login(self.client)

            def shown(**args):
                return self.client.get("/moderator", query_string=args).get_data(as_text=True).count('class="ticket"')

            self.assertEqual([shown(page=p) for p in (1, 2, 3)], [3, 3, 1])
            self.assertEqual(shown(page=99), 1)     # слишком большой номер -> последняя страница
            self.assertEqual(shown(page="abc"), 3)  # не число -> первая страница
        finally:
            config.PAGE_SIZE = old


class ErrorPageTests(Base):
    def test_wrong_method_shows_friendly_page(self):
        r = self.client.put("/")
        self.assertEqual(r.status_code, 405)
        self.assertIn("На главную", r.get_data(as_text=True))

    def test_unexpected_error_shows_friendly_page_without_details(self):
        self.login(self.client)
        with mock.patch.object(tickets, "list_tickets", side_effect=RuntimeError("boom")):
            r = self.client.get("/moderator")
        html = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 500)
        self.assertIn("На главную", html)
        self.assertNotIn("boom", html)


if __name__ == "__main__":
    unittest.main()
