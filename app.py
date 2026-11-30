"""Маршруты сайта (какая страница по какому адресу). Правила сервиса — в tickets.py, защита — в security.py."""
import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import (Flask, abort, flash, g, make_response, redirect, render_template,
                   request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

import community
import config
import db
import security
from school_map import SCHOOL_FLOOR_PLANS
import tickets

DEVICE_COOKIE = "did"

app = Flask(__name__)
app.secret_key = config.load_secret_key()
app.permanent_session_lifetime = timedelta(minutes=config.SESSION_MINUTES)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=config.COOKIE_SECURE,
)
if config.TRUST_PROXY:
    # Сайт за прокси: настоящий IP клиента берём из заголовка X-Forwarded-For, который добавил наш прокси.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)

if not db.USE_PG:
    db.init_db()  # в Supabase таблицы создаются один раз (python db.py), а у роли сайта нет прав на DDL
app.teardown_appcontext(db.close)

try:
    _TZ = ZoneInfo(config.APP_TZ)
except Exception:  # нет базы часовых поясов — показываем UTC
    _TZ = timezone.utc


# ---------------------------------------------------------------- общее для всех страниц

@app.template_filter("dt")
def format_dt(ts: int) -> str:
    return datetime.fromtimestamp(ts, _TZ).strftime("%d.%m.%Y %H:%M")


@app.context_processor
def inject_globals():
    return {
        "csrf": security.csrf_token,
        "CATEGORIES": config.CATEGORIES,
        "STATUSES": config.STATUSES,
        "NEXT_STATUSES": config.NEXT_STATUSES,
        "STATUS_HINTS": config.STATUS_HINTS,
        "TEXT_MAX": config.TEXT_MAX,
        "DORMITORY_ROOMS_MAX": config.DORMITORY_ROOMS_MAX,
        "SCHOOL_ROOMS_MAX": config.SCHOOL_ROOMS_MAX,
        "SCHOOL_FLOOR_MAX": config.SCHOOL_FLOOR_MAX,
        "PUBLIC_TEXT_MAX": config.PUBLIC_TEXT_MAX,
        "COMMENT_MAX": config.COMMENT_MAX,
        "DORMITORY_FLOORS": config.DORMITORY_FLOORS,
        "DORMITORY_TOPICS": config.DORMITORY_TOPICS,
        "COMMUNITY_STATES": config.COMMUNITY_STATES,
        "is_mod": bool(session.get("mod")),
    }


@app.before_request
def protect_posts():
    if request.method == "POST":
        security.verify_csrf(request.form.get("csrf", ""))


@app.after_request
def add_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    # Скрипты и стили — только свои файлы из /static (inline запрещён): это защита от XSS.
    resp.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    if not request.path.startswith("/static"):
        resp.headers["Cache-Control"] = "no-store"  # страницы с кодами и ответами не кэшируем
    new_token = g.get("new_device_token")
    if new_token:
        # Устройство «запоминается» случайным токеном в cookie на год.
        resp.set_cookie(DEVICE_COOKIE, new_token, max_age=365 * 24 * 3600, httponly=True,
                        samesite="Lax", secure=config.COOKIE_SECURE)
    return resp


def ip() -> str:
    return request.remote_addr or "unknown"


def device_token() -> str:
    """Токен этого устройства из cookie. Если cookie ещё нет — создаём новый; ответ запомнит его (см. add_headers)."""
    token = request.cookies.get(DEVICE_COOKIE)
    if not token:
        token = g.get("new_device_token") or security.new_device_token()
        g.new_device_token = token
    return token


def parse_page(raw) -> int:
    """Номер страницы из адреса; всё, что не похоже на число, — первая страница."""
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 1


def minutes(seconds: int) -> int:
    return max(1, math.ceil(seconds / 60))


def error_page(code: int, title: str, text: str):
    return render_template("error.html", title=title, text=text), code


@app.errorhandler(400)
def bad_request(_e):
    return error_page(400, "Не получилось отправить", "Страница устарела. Обновите её и попробуйте ещё раз.")


@app.errorhandler(404)
def not_found(_e):
    return error_page(404, "Страница не найдена", "Проверьте адрес или вернитесь на главную.")


@app.errorhandler(405)
def method_not_allowed(_e):
    return error_page(405, "Так нельзя", "Эта страница так не открывается. Вернитесь на главную.")


@app.errorhandler(500)
def server_error(_e):
    # Текст ошибки ученику не показываем; Flask уже записал полный traceback в лог.
    return error_page(500, "Что-то пошло не так", "Ошибка на нашей стороне. Попробуйте ещё раз через минуту.")


@app.errorhandler(503)
def community_unavailable(_e):
    return error_page(503, "Обсуждения временно недоступны",
                      "Школьное обращение можно отправить с главной и проверить по коду.")


# ---------------------------------------------------------------- ученик

@app.get("/")
def index():
    values = {}
    if request.args.get("place") == "dormitory":
        floor = request.args.get("floor", type=int)
        selected = set(request.args.getlist("room"))
        rooms = (str(number) for number in config.FLOOR_ROOMS.get(floor, ()))
        values = {"place": "dormitory", "floor": str(floor) if floor in config.DORMITORY_FLOORS else "",
                  "room": ", ".join(number for number in rooms if number in selected)}
    elif request.args.get("place") == "school":
        floor = tickets.school_floor(request.args.get("school_floor", ""))
        rooms = dict.fromkeys(room.strip() for room in request.args.getlist("room") if room.strip())
        values = {"school_floor": str(floor) if floor else "",
                  "room": ", ".join(rooms)[:config.SCHOOL_ROOMS_MAX]}
    if request.args.get("discussion") == "1":
        values["open_discussion"] = "1"
    return render_template("submit.html", values=values, errors={})


@app.post("/")
def submit():
    clean, errors = tickets.clean_form(request.form)
    token = device_token()
    limited = None

    if errors:
        resp = make_response(render_template("submit.html", values=request.form, errors=errors), 400)
    else:
        conn = db.get()
        if (clean["dormitory"] is not None or clean["public_text"] is not None) and not db.community_ready(conn):
            return render_template("submit.html", values=request.form, errors={}, community_unavailable=True), 503
        try:
            _, ticket_id = tickets.create_ticket(
                conn, device_hash=security.device_key(token), ip=ip(), **clean
            )
            resp = redirect(url_for("sent_status", token=security.sign_receipt(ticket_id)))
        except security.RateLimited as e:
            limited = minutes(e.retry_after)
            resp = make_response(
                render_template("submit.html", values=request.form, errors={}, limited=limited), 429
            )

    return resp


@app.get("/status/sent/<token>")
def sent_status(token):
    ticket_id = security.receipt_ticket_id(token)
    ticket = tickets.get_by_id(db.get(), ticket_id) if ticket_id is not None else None
    if ticket is None:
        return render_template("status.html", ticket=None, receipt_unavailable=True), 404

    if request.args.get("download") == "1":
        status_url = url_for("status", _external=True)
        text = (f"Школьные обращения\nКод обращения: {ticket['code']}\n"
                f"Проверить статус: {status_url}\n\n"
                "Введите код на странице проверки. Храните квитанцию у себя.\n")
        resp = make_response(text)
        resp.headers["Content-Type"] = "text/plain; charset=utf-8"
        resp.headers["Content-Disposition"] = 'attachment; filename="school-appeal.txt"'
        return resp

    return render_template("status.html", ticket=ticket,
                           receipt_url=url_for("sent_status", token=token, download=1))


@app.route("/status", methods=["GET", "POST"])
def status():
    # Ссылки старой версии остаются рабочими. Форма отправляет код в теле POST.
    values = request.form if request.method == "POST" else request.args
    raw = values.get("code", "").strip()
    if not raw:
        return render_template("status.html", ticket=None, searched=False)

    conn = db.get()
    device = security.device_key(device_token())
    try:
        security.check_attempts(conn, "lookup_fail", device, ip(), config.LOOKUP_FAIL_LIMIT,
                                config.LOOKUP_IP_FAIL_LIMIT, config.LOOKUP_WINDOW)
    except security.RateLimited as e:
        return error_page(429, "Слишком много неверных кодов",
                          f"Попробуйте снова через {minutes(e.retry_after)} мин.")

    code = tickets.normalize_code(raw)
    ticket = tickets.get_by_code(conn, code) if code else None
    if ticket is None:
        security.record_failure(conn, "lookup_fail", device, ip())  # подбор кодов упирается в лимит
        return render_template("status.html", ticket=None, searched=True, raw=raw), 404
    return render_template("status.html", ticket=ticket, searched=True)


# ---------------------------------------------------------------- общежитие и открытые обсуждения

def dormitory_floor():
    floor = request.args.get("floor", 1, type=int)
    return floor if floor in config.DORMITORY_FLOORS else 1


@app.get("/campus")
def campus():
    if request.args.get("building") == "dormitory":
        return redirect(url_for("dormitory", floor=dormitory_floor()))
    floor = request.args.get("floor", 1, type=int)
    if floor not in SCHOOL_FLOOR_PLANS:
        floor = 1
    return render_template("campus.html", floor=floor, floors=SCHOOL_FLOOR_PLANS, plan=SCHOOL_FLOOR_PLANS[floor])


@app.get("/campus/plan/<int:floor>.svg")
def school_plan_image(floor: int):
    plan = SCHOOL_FLOOR_PLANS.get(floor)
    if plan is None:
        abort(404)
    return app.response_class(render_template("school_plan.svg", floor=floor, plan=plan),
                              mimetype="image/svg+xml")


@app.get("/dormitory")
def dormitory():
    floor = dormitory_floor()
    return render_template("dormitory.html", floor=floor, rooms=config.FLOOR_ROOMS[floor])


def community_connection():
    conn = db.get()
    if not db.community_ready(conn):
        abort(503)
    return conn


@app.get("/discussions")
def discussions():
    area = request.args.get("area", "")
    if area not in {"school", "dormitory"}:
        area = ""
    page = min(parse_page(request.args.get("page")), 10_000)
    posts, more = community.list_public_posts(community_connection(), area, page)
    return render_template("discussions.html", posts=posts, area=area, page=page, more=more)


def render_discussion(post_id: int, *, page: int = 1, draft: str = "", error=None, code=200):
    if not 0 < post_id < 2**63:
        abort(404)
    conn = community_connection()
    post = community.get_public_post(conn, post_id)
    if post is None:
        abort(404)
    comments, more = community.list_public_comments(conn, post_id, page)
    return render_template("discussion.html", post=post, comments=comments, more=more,
                           page=page, draft=draft, error=error), code


@app.get("/discussions/<int:post_id>")
def discussion(post_id: int):
    return render_discussion(post_id, page=min(parse_page(request.args.get("page")), 10_000))


@app.post("/discussions/<int:post_id>/comments")
def discussion_comment(post_id: int):
    if not 0 < post_id < 2**63:
        abort(404)
    draft = community.clean_text(request.form.get("comment", ""))
    if not draft or len(draft) > config.COMMENT_MAX or "\x00" in draft:
        return render_discussion(post_id, draft=draft, code=422,
                                 error=f"Введите комментарий до {config.COMMENT_MAX} символов.")
    try:
        community.add_comment(community_connection(), post_id, draft,
                              device_key=security.device_key(device_token()), ip=ip())
    except community.Missing:
        abort(404)
    except security.RateLimited as exc:
        return render_discussion(post_id, draft=draft, code=429,
                                 error=f"Лимит комментариев исчерпан. Попробуйте через {minutes(exc.retry_after)} мин.")
    flash("Комментарий отправлен на проверку.", "discussion")
    return redirect(url_for("discussion", post_id=post_id), code=303)


# ---------------------------------------------------------------- модератор

@app.route("/moderator/login", methods=["GET", "POST"])
def moderator_login():
    configured = security.password_configured()
    if request.method == "GET":
        return render_template("login.html", error=None, configured=configured)

    conn = db.get()
    try:
        attempt = security.reserve_attempt(
            conn, "login_fail", security.device_key(device_token()), ip(),
            config.LOGIN_FAIL_LIMIT, config.LOGIN_IP_FAIL_LIMIT, config.LOGIN_WINDOW)
    except security.RateLimited as e:
        return render_template("login.html", configured=configured,
                               error=f"Слишком много попыток. Подождите {minutes(e.retry_after)} мин."), 429

    if security.check_moderator_password(request.form.get("password", "")):
        security.refund_attempt(conn, attempt)  # верный пароль не расходует лимит неверных
        session.clear()  # новая сессия после входа
        session.permanent = True
        session["mod"] = True
        return redirect(url_for("moderator"))

    # попытка уже занята (reserve_attempt), так что неверный пароль больше ничего не записывает
    return render_template("login.html", error="Неверный пароль.", configured=configured), 401


@app.post("/moderator/logout")
def moderator_logout():
    session.clear()
    return redirect(url_for("moderator_login"))


def render_moderator(status_filter: str, page: int = 1, error=None, draft=None, code=200,
                     *, conflict_ticket=None):
    conn = db.get()
    all_counts = tickets.counts(conn)
    total = all_counts[status_filter] if status_filter else all_counts["all"]
    pages = max(1, math.ceil(total / config.PAGE_SIZE))
    page = min(max(page, 1), pages)  # страницу «99» превращаем в последнюю
    # После конфликта обращение могло сменить статус и исчезнуть из текущего фильтра.
    rows = [conflict_ticket] if conflict_ticket is not None else tickets.list_tickets(conn, status_filter, page)
    return render_template(
        "moderator.html",
        rows=rows,
        counts=all_counts,
        current=status_filter,
        page=page,
        pages=pages,
        error=error,
        draft=draft or {},  # то, что модератор успел ввести, — чтобы не потерять при ошибке
        conflict_ticket=conflict_ticket,
    ), code


@app.get("/moderator")
@security.mod_required
def moderator():
    status_filter = request.args.get("status", "")
    if status_filter not in config.STATUSES:
        status_filter = ""
    return render_moderator(status_filter, parse_page(request.args.get("page")))


@app.get("/moderator/discussions")
@security.mod_required
def moderate_discussions():
    kind = request.args.get("kind", "posts")
    if kind not in {"posts", "comments"}:
        kind = "posts"
    state = request.args.get("state", "pending")
    if state not in config.COMMUNITY_STATES:
        state = "pending"
    page = min(parse_page(request.args.get("page")), 10_000)
    items, more = community.moderation_queue(community_connection(), kind, state, page)
    return render_template("moderation_discussion.html", items=items, kind=kind,
                           state=state, page=page, more=more)


@app.post("/moderator/discussions/<kind>/<int:item_id>")
@security.mod_required
def moderate_discussion_item(kind: str, item_id: int):
    if kind not in {"posts", "comments"} or not 0 < item_id < 2**63:
        abort(404)
    expected = request.form.get("current_state", "")
    new_state = request.form.get("state", "")
    if expected not in config.COMMUNITY_STATES or new_state not in {"published", "hidden"} or expected == new_state:
        abort(400)
    try:
        community.moderate(community_connection(), kind, item_id, expected, new_state)
    except community.Missing:
        abort(404)
    except community.Stale:
        return error_page(409, "Запись уже проверена", "Откройте очередь заново, чтобы увидеть актуальное решение.")
    flash("Запись опубликована." if new_state == "published" else "Запись скрыта.", "moderation")
    return redirect(url_for("moderate_discussions", kind=kind, state=expected), code=303)


@app.post("/moderator/tickets/<int:ticket_id>")
@security.mod_required
def moderator_update(ticket_id):
    f = request.form
    back = f.get("back_status", "")
    if back not in config.STATUSES:
        back = ""
    back_page = parse_page(f.get("back_page"))
    try:
        version = int(f.get("version", ""))
    except ValueError:
        abort(400)

    try:
        tickets.update_ticket(db.get(), ticket_id, version, f.get("status", "").strip(),
                              f.get("reply", "").strip(), f.get("reject_reason", "").strip())
    except tickets.NotFound:
        abort(404)
    except tickets.Conflict:
        current_ticket = tickets.get_by_id(db.get(), ticket_id)
        if current_ticket is None:
            abort(404)
        return render_moderator(back, back_page, draft={ticket_id: f}, code=409, error=(
            ticket_id, "Пока вы писали, это обращение уже изменил другой модератор. "
                       "Ниже показаны актуальные данные, а в форме остался ваш черновик. "
                       "Проверьте изменения перед повторным сохранением."), conflict_ticket=current_ticket)
    except tickets.Invalid as e:
        return render_moderator(back, back_page, draft={ticket_id: f}, code=422, error=(ticket_id, str(e)))

    flash("Сохранено.")
    return redirect(url_for("moderator", status=back or None,
                            page=back_page if back_page > 1 else None) + f"#t{ticket_id}")


if __name__ == "__main__":
    app.run(port=5000)
