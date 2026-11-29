"""Рабочее Flask-приложение «бережно» на SQLite.

Расчётные алгоритмы Ангелины временно изолированы в функциях _stub_*.
После слияния feature/algorithms эти функции и TODO(ALGORITHMS) заменяются
реальными импортами без изменения маршрутов и контрактов шаблонов.
"""
import calendar
import hmac
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import secrets
from zoneinfo import ZoneInfo

from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template,
    request, session, url_for
)

import database
from algorithms import pause_manager
from auth import init_auth, login_required
from ai_client import init_ai_routes
from constants import DAYS, PERIODS


BASE_DIR = Path(__file__).resolve().parent
MONTH_NAMES = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря"
)
WEEKDAY_NAMES = (
    "понедельник", "вторник", "среда", "четверг",
    "пятница", "суббота", "воскресенье"
)


def load_secret_key(app):
    """Возвращает постоянный ключ из окружения или instance/secret_key."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_path = Path(app.instance_path) / "secret_key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if not key_path.exists():
        key_path.write_text(secrets.token_hex(32), encoding="utf-8")
    return key_path.read_text(encoding="utf-8").strip()


def load_json_data(filename, default):
    path = BASE_DIR / "data" / filename
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def current_time():
    """Текущее локальное время приложения с настроенным часовым поясом."""
    return datetime.now(ZoneInfo(current_app.config["TIMEZONE"]))


def current_date():
    """Текущая локальная дата приложения."""
    return current_time().date()


# =====================================================================
# TODO(ALGORITHMS): временные заглушки до мержа feature/algorithms
# =====================================================================
def _stub_current_period(hour: int) -> str:
    if hour < 12:
        return "morning"
    return "day" if hour < 18 else "evening"


def _stub_daily_plan(habits, today_logs, work_days, today_date):
    weekday = today_date.weekday()
    log_by_habit = {row["habit_id"]: row for row in today_logs}
    tasks = []
    for habit in habits:
        effective_days = pause_manager.get_effective_days(
            habit["days"], work_days
        )
        if weekday not in effective_days:
            continue
        item = dict(habit)
        log = log_by_habit.get(habit["id"])
        item["status"] = log["status"] if log else "pending"
        item["streak"] = 0  # TODO(ALGORITHMS): streak_calculator
        tasks.append(item)

    focus = next(
        (task for task in tasks if task.get("is_focus")),
        tasks[0] if tasks else None
    )
    done_count = sum(
        1 for task in tasks if task["status"] in ("done", "minimum")
    )
    groups = [
        {
            **period,
            "tasks": [
                task for task in tasks
                if task["period"] == period["id"]
                and (not focus or task["id"] != focus["id"])
            ],
        }
        for period in PERIODS
    ]
    return {
        "tasks": tasks,
        "focus": focus,
        "groups": groups,
        "completed": done_count,
        "total": len(tasks),
    }


def _stub_weekly_stats(logs):
    done = sum(1 for row in logs if row["status"] == "done")
    minimum = sum(1 for row in logs if row["status"] == "minimum")
    completed = done + minimum
    return {
        "streak": 0,       # TODO(ALGORITHMS): streak_calculator
        "longest": 0,      # TODO(ALGORITHMS): streak_calculator
        "completed": completed,
        "planned": max(completed, 1),
        "minimums": minimum,
    }


def _stub_heatmap(today):
    """Пустая календарная матрица; расчёт уровней подключит Ангелина."""
    weeks = calendar.monthcalendar(today.year, today.month)
    return [
        [
            {"day": day or None, "level": 0}
            for day in week
        ]
        for week in weeks
    ]


def _date_label(value):
    return (
        f"{WEEKDAY_NAMES[value.weekday()]}, "
        f"{value.day} {MONTH_NAMES[value.month - 1]}"
    )


def _render_habit_form(form, errors=None, status=200):
    habits = database.get_user_habits(g.user["id"])
    templates = load_json_data("templates.json", [])
    return render_template(
        "habit_form.html",
        active="habits",
        form=form,
        errors=errors or [],
        templates=templates,
        limit_warning=len(habits) >= 5 and not form.get("id"),
    ), status


def _empty_habit():
    return {
        "name": "",
        "type": "useful",
        "trigger": "",
        "action": "",
        "period": "morning",
        "goal": "",
        "minimum": "",
        "days": [0, 1, 2, 3, 4],
        "is_focus": False,
        "replacement_plan": "",
    }


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=None,
        DATABASE_PATH=os.environ.get(
            "DATABASE_PATH", str(Path(app.instance_path) / "berezhno.db")
        ),
        TIMEZONE=os.environ.get("TIMEZONE", "Europe/Moscow"),
        MAX_CONTENT_LENGTH=64 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)

    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = load_secret_key(app)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    database.DB_PATH = Path(app.config["DATABASE_PATH"])
    database.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    database.init_db()

    @app.before_request
    def prepare_request():
        # DB_PATH выбирается из конфигурации конкретного приложения.
        # Статические файлы не открывают SQLite-соединение.
        if request.endpoint != "static":
            database.DB_PATH = Path(current_app.config["DATABASE_PATH"])

        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)

        if request.method == "POST":
            expected = session.get("csrf_token", "")
            submitted = (
                request.form.get("csrf_token")
                or request.headers.get("X-CSRF-Token", "")
            )
            if not expected or not submitted or not hmac.compare_digest(
                expected.encode("utf-8"), submitted.encode("utf-8")
            ):
                abort(400, description="Форма устарела. Обнови страницу и попробуй ещё раз.")

    init_auth(app)
    init_ai_routes(app)

    @app.after_request
    def set_security_headers(response):
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.context_processor
    def common_context():
        user = getattr(g, "user", None) or {"id": None, "name": "Гость"}
        habit_count = (
            len(database.get_user_habits(user["id"]))
            if user.get("id") is not None else 0
        )
        return {
            "user": user,
            "days": DAYS,
            "periods": PERIODS,
            "csrf_token": session.get("csrf_token", ""),
            "habit_count": habit_count,
        }

    @app.template_filter("day_word")
    def day_word(value):
        number = abs(int(value))
        if 11 <= number % 100 <= 14:
            return "дней"
        return (
            "день" if number % 10 == 1
            else "дня" if number % 10 in (2, 3, 4)
            else "дней"
        )

    @app.template_filter("schedule_label")
    def schedule_label(values):
        values = sorted(int(value) for value in (values or []))
        if len(values) == 7:
            return "Каждый день"
        if values == [0, 1, 2, 3, 4]:
            return "5 дней в неделю"
        names = {day["value"]: day["short"] for day in DAYS}
        return ", ".join(names[value] for value in values if value in names)

    @app.get("/")
    @login_required
    def index():
        return redirect(url_for("today"))

    @app.get("/today")
    @login_required
    def today():
        today_value = current_date()
        today_str = today_value.isoformat()
        user_id = g.user["id"]

        habits = database.get_user_habits(user_id)
        today_logs = database.get_user_logs(user_id, today_str, today_str)
        pauses = database.get_user_pauses(user_id)
        settings = database.get_user_schedule(user_id)
        paused = pause_manager.is_date_paused(today_str, pauses)

        plan = _stub_daily_plan(
            habits, today_logs, settings["work_days"], today_value
        )
        logs = {row["habit_id"]: row["status"] for row in today_logs}

        soft_habit_id = session.get("soft_habit_id")
        if session.get("soft_habit_date") != today_str:
            session.pop("soft_habit_id", None)
            soft_habit_id = None
        if soft_habit_id not in {habit["id"] for habit in plan["tasks"]}:
            soft_habit_id = None
            session.pop("soft_habit_id", None)

        stats = _stub_weekly_stats(
            database.get_user_logs(
                user_id, (today_value - timedelta(days=6)).isoformat(), today_str
            )
        )
        tips = load_json_data("daily_tips.json", [])
        tip = tips[0] if tips else {
            "title": "Начни с малого",
            "text": "Небольшие действия легче повторять регулярно.",
            "footnote": "Меньше давления, больше заботы",
        }

        return render_template(
            "today.html",
            active="today",
            date_label=_date_label(today_value),
            focus=plan["focus"],
            groups=plan["groups"],
            logs=logs,
            completed=plan["completed"],
            total=plan["total"],
            stats=stats,
            paused=paused,
            soft_habit_id=soft_habit_id,
            tip=tip,
            current_period=_stub_current_period(current_time().hour),
            greeting={
                "morning": "Доброе утро",
                "day": "Добрый день",
                "evening": "Добрый вечер",
            }[_stub_current_period(current_time().hour)],
        )

    @app.get("/habits")
    @login_required
    def habits():
        selected = request.args.get("type", "all")
        if selected not in ("all", "useful", "replacement"):
            selected = "all"
        items = database.get_user_habits(g.user["id"])
        # TODO(ALGORITHMS): habits_manager.filter_and_sort_habits.
        items.sort(key=lambda item: not item["is_focus"])
        for item in items:
            item["streak"] = 0
            item["clean_days"] = 0
        counts = {
            "all": len(items),
            "useful": sum(item["type"] == "useful" for item in items),
            "replacement": sum(item["type"] == "replacement" for item in items),
        }
        if selected != "all":
            items = [item for item in items if item["type"] == selected]
        return render_template(
            "habits.html", active="habits",
            habits=items, selected=selected, counts=counts
        )

    @app.get("/habits/new")
    @login_required
    def new_habit():
        return _render_habit_form(_empty_habit())

    @app.get("/habits/<int:habit_id>/edit")
    @login_required
    def edit_habit(habit_id):
        habit = database.get_habit_by_id(habit_id, g.user["id"])
        if habit is None:
            abort(404)
        return _render_habit_form(habit)

    @app.post("/habits/save")
    @login_required
    def save_habit():
        field_limits = {
            "name": 100,
            "trigger": 160,
            "action": 160,
            "goal": 120,
            "minimum": 120,
            "replacement_plan": 400,
        }
        labels = {
            "name": "Название",
            "trigger": "После какого события",
            "action": "Обычное действие",
            "goal": "Обычный шаг",
            "minimum": "Минимальный шаг",
            "replacement_plan": "План замены",
        }
        form = _empty_habit()
        errors = []

        for key, limit in field_limits.items():
            value = request.form.get(key, "").strip()
            form[key] = value
            if len(value) > limit:
                errors.append(f"Поле «{labels[key]}» должно быть не длиннее {limit} символов.")

        for key in ("name", "trigger", "action", "goal", "minimum"):
            if not form[key]:
                errors.append(f"Заполни поле «{labels[key]}».")

        form["type"] = request.form.get("type", "useful")
        form["period"] = request.form.get("period", "morning")
        if form["type"] not in ("useful", "replacement"):
            errors.append("Выбери корректный тип привычки.")
        if form["period"] not in ("morning", "day", "evening"):
            errors.append("Выбери корректное время суток.")
        if form["type"] == "replacement" and not form["replacement_plan"]:
            errors.append("Заполни поле «План замены».")

        raw_days = request.form.getlist("days")
        try:
            form["days"] = sorted({int(value) for value in raw_days})
        except (TypeError, ValueError):
            form["days"] = []
        if not form["days"] or any(day not in range(7) for day in form["days"]):
            errors.append("Выбери хотя бы один корректный день недели.")

        form["is_focus"] = request.form.get("is_focus") == "on"
        raw_id = request.form.get("id", "").strip()
        if raw_id:
            try:
                habit_id = int(raw_id)
            except ValueError:
                abort(400, description="Некорректный идентификатор привычки.")
            if database.get_habit_by_id(habit_id, g.user["id"]) is None:
                abort(404)
            form["id"] = habit_id

        if errors:
            return _render_habit_form(form, errors, 400)

        saved_id = database.save_habit(g.user["id"], form)
        if saved_id is None:
            abort(404)

        flash(
            "Привычка обновлена." if form.get("id") else "Новая привычка добавлена. Начни с малого!",
            "success"
        )
        return redirect(url_for("habits"), code=303)

    @app.post("/habits/<int:habit_id>/log")
    @login_required
    def log_habit(habit_id):
        user_id = g.user["id"]
        habit = database.get_habit_by_id(habit_id, user_id)
        if habit is None:
            abort(404)

        status = request.form.get("status")
        if status not in ("done", "minimum", "reset"):
            abort(400, description="Неизвестный статус отметки.")

        today_value = current_date()
        today_str = today_value.isoformat()
        pauses = database.get_user_pauses(user_id)
        if status != "reset" and pause_manager.is_date_paused(today_str, pauses):
            flash("Сейчас действует пауза. Отметки временно недоступны.", "info")
            return redirect(url_for("today"), code=303)

        settings = database.get_user_schedule(user_id)
        effective_days = pause_manager.get_effective_days(
            habit["days"], settings["work_days"]
        )
        if status != "reset" and today_value.weekday() not in effective_days:
            abort(400, description="Сегодня эта привычка не входит в расписание.")

        if status == "reset":
            database.delete_habit_log(user_id, habit_id, today_str)
            if session.get("soft_habit_id") == habit_id:
                session.pop("soft_habit_id", None)
                session.pop("soft_habit_date", None)
            flash("Отметка отменена. Можно выбрать другой шаг.", "info")
        else:
            saved = database.upsert_habit_log(
                user_id, habit_id, today_str, status
            )
            if not saved:
                abort(404)
            session.pop("soft_habit_id", None)
            session.pop("soft_habit_date", None)
            flash(
                "Минимум — тоже прогресс." if status == "minimum"
                else "Ещё один маленький шаг выполнен.",
                "success"
            )
        return redirect(url_for("today"), code=303)

    @app.get("/schedule")
    @login_required
    def schedule():
        user_id = g.user["id"]
        today_str = current_date().isoformat()
        settings = database.get_user_schedule(user_id)
        pauses = database.get_user_pauses(user_id)
        visible = pause_manager.get_visible_pause(pauses, today_str)
        active_now = bool(
            visible
            and visible["start_date"] <= today_str < visible["end_date"]
        )
        planned = bool(visible and visible["start_date"] > today_str)
        schedule_data = {
            **settings,
            "days": settings["work_days"],
            "pause_active": active_now,
            "pause_planned": planned,
            "duration": "dates" if visible and visible["start_date"] != today_str else "today",
            "start": visible["start_date"] if visible else "",
            "end": visible["end_date"] if visible else "",
        }
        return render_template(
            "schedule.html", active="habits",
            schedule=schedule_data, errors=[], recommendation=None
        )

    @app.post("/schedule/save")
    @login_required
    def save_schedule():
        user_id = g.user["id"]
        today_str = current_date().isoformat()
        intent = request.form.get("intent", "save")
        if intent not in ("save", "pause", "resume"):
            abort(400, description="Неизвестное действие с расписанием.")

        raw_days = request.form.getlist("days")
        try:
            work_days = sorted({int(value) for value in raw_days})
        except (TypeError, ValueError):
            work_days = []
        if not work_days or any(day not in range(7) for day in work_days):
            abort(400, description="Выбери хотя бы один рабочий день.")

        reminders = request.form.get("reminders") == "on"

        if intent == "resume":
            database.save_user_schedule(user_id, work_days, reminders)
            database.deactivate_pauses(user_id, today_str)
            flash("Пауза завершена. Возвращайся в комфортном темпе.", "success")
            return redirect(url_for("schedule"), code=303)

        if intent == "pause":
            result = pause_manager.build_pause_range(
                request.form.get("duration", "today"),
                today_str,
                request.form.get("start", ""),
                request.form.get("end", ""),
            )
            if not result["is_valid"]:
                settings = database.get_user_schedule(user_id)
                schedule_data = {
                    **settings, "days": settings["work_days"],
                    "pause_active": False, "pause_planned": False,
                    "duration": request.form.get("duration", "today"),
                    "start": request.form.get("start", ""),
                    "end": request.form.get("end", ""),
                }
                return render_template(
                    "schedule.html", active="habits",
                    schedule=schedule_data, errors=[result["error"]],
                    recommendation=None
                ), 400

            database.save_user_schedule(user_id, work_days, reminders)
            database.create_pause(
                user_id, result["start_date"], result["end_date"], today_str
            )
            flash("Пауза сохранена. История предыдущих дней остаётся на месте.", "success")
        else:
            database.save_user_schedule(user_id, work_days, reminders)
            flash("Расписание сохранено.", "success")

        return redirect(url_for("schedule"), code=303)

    @app.get("/support")
    @login_required
    def support():
        user_id = g.user["id"]
        reasons = load_json_data("miss_reasons.json", [])
        today_str = current_date().isoformat()
        today_logs = database.get_user_logs(user_id, today_str, today_str)
        selected = next(
            (row.get("reason") for row in today_logs if row["status"] == "skipped" and row.get("reason")),
            None
        )
        habits = database.get_user_habits(user_id)
        focus = next(
            (habit for habit in habits if habit.get("is_focus")),
            habits[0] if habits else None
        )
        selected_detail = next(
            (item for item in reasons if item["id"] == selected),
            next((item for item in reasons if item["id"] == "other"), None)
        )
        return render_template(
            "support.html", active="support",
            reasons=reasons, selected_reason=selected,
            selected_advice=selected_detail, focus=focus
        )

    @app.post("/support/<action>")
    @login_required
    def support_action(action):
        if action not in ("step", "skip"):
            abort(404)
        user_id = g.user["id"]
        reason = request.form.get("reason")
        reasons = load_json_data("miss_reasons.json", [])
        if reason not in {item["id"] for item in reasons}:
            abort(400, description="Выбери причину из списка.")

        habits = database.get_user_habits(user_id)
        focus = next(
            (habit for habit in habits if habit.get("is_focus")),
            habits[0] if habits else None
        )
        if focus is None:
            flash("Сначала добавь привычку — тогда мы подберём мягкий шаг.", "info")
            return redirect(url_for("habits"), code=303)

        today_str = current_date().isoformat()
        if action == "step":
            session["soft_habit_id"] = focus["id"]
            session["soft_habit_date"] = today_str
            flash("Мягкий шаг выбран. Отметь его после выполнения.", "success")
        else:
            saved = database.upsert_habit_log(
                user_id, focus["id"], today_str, "skipped", reason
            )
            if not saved:
                abort(404)
            session.pop("soft_habit_id", None)
            session.pop("soft_habit_date", None)
            flash("Сегодня можно выдохнуть. Пропуск сохранён без штрафов.", "info")
        return redirect(url_for("today"), code=303)

    @app.get("/statistics")
    @login_required
    def statistics():
        user_id = g.user["id"]
        today_value = current_date()
        week_start = today_value - timedelta(days=6)
        habits = database.get_user_habits(user_id)
        logs = database.get_user_logs(
            user_id, week_start.isoformat(), today_value.isoformat()
        )
        pauses = database.get_user_pauses(user_id)
        stats = _stub_weekly_stats(logs)
        year, month = today_value.year, today_value.month
        return render_template(
            "statistics.html",
            active="statistics",
            stats=stats,
            habits=habits,
            logs=logs,
            pauses=pauses,
            heatmap=_stub_heatmap(today_value),
            days=DAYS,
            month_name=MONTH_NAMES[month - 1].capitalize(),
            month_year=year,
        )

    @app.get("/settings")
    @login_required
    def settings():
        return render_template(
            "settings.html", active="settings",
            habit_count=len(database.get_user_habits(g.user["id"])),
            demo_mode=False
        )

    def render_error(error, code, message=None):
        defaults = {
            400: "Запрос заполнен некорректно. Проверь данные и попробуй ещё раз.",
            404: "Похоже, такой страницы или привычки нет.",
            405: "Это действие недоступно для выбранного адреса.",
            500: "Что-то пошло не так на нашей стороне. Попробуй ещё раз позже.",
        }
        # Werkzeug's default 405 description is English; always show our
        # localized message unless the route supplied its own explanation.
        if message:
            description = message
        elif code == 405:
            description = defaults[405]
        else:
            description = getattr(error, "description", "") or defaults.get(
                code, "Не удалось выполнить запрос."
            )
        return render_template(
            "error.html", active="", code=code, message=description
        ), code

    @app.errorhandler(400)
    def bad_request(error):
        return render_error(error, 400)

    @app.errorhandler(404)
    def not_found(error):
        return render_error(error, 404, "Похоже, такой страницы или привычки нет.")

    @app.errorhandler(405)
    def method_not_allowed(error):
        return render_error(error, 405)

    @app.errorhandler(500)
    def internal_error(error):
        return render_error(error, 500, "Что-то пошло не так на нашей стороне. Попробуй ещё раз позже.")

    @app.errorhandler(413)
    def request_too_large(error):
        return render_error(error, 400, "Форма слишком большая. Уменьши объём данных и попробуй ещё раз.")

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "5000")),
        debug=False
    )
