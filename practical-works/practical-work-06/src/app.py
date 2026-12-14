"""Рабочее Flask-приложение «бережно» на SQLite."""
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
from algorithms import (
    daily_planner,
    habits_manager,
    miss_support,
    pause_manager,
    schedule_adapter,
    statistics_heatmap,
    streak_calculator,
)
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
# Адаптеры алгоритмов (стыковка database.py, pause_manager и algorithms/*)
# =====================================================================
def _with_effective_days(habits, work_days):
    """Возвращает копии привычек с днями, пересечёнными с рабочими днями."""
    result = []
    for habit in habits:
        item = dict(habit)
        item["days"] = pause_manager.get_effective_days(
            habit.get("days", []), work_days
        )
        result.append(item)
    return result


def _attach_habit_streaks(habits, all_logs, pauses, today_str):
    """Дописывает в копии привычек реальные streak и clean_days."""
    enriched = []
    for habit in habits:
        item = dict(habit)
        if item.get("type") == "replacement":
            clean = streak_calculator.calculate_clean_days(
                item, all_logs, today_str
            )
            item["clean_days"] = clean.get("clean_days", 0)
            st = streak_calculator.calculate_habit_streak(
                item, all_logs, pauses, today_str
            )
            item["streak"] = st.get("current_streak", 0)
        else:
            st = streak_calculator.calculate_habit_streak(
                item, all_logs, pauses, today_str
            )
            item["streak"] = st.get("current_streak", 0)
            item["clean_days"] = 0
        enriched.append(item)
    return enriched


def _build_daily_plan(
    effective_habits, all_logs, today_logs, pauses, today_str, current_hour
):
    """Собирает план на сегодня через daily_planner и streak_calculator."""
    today_habits = daily_planner.get_today_habits(
        effective_habits, today_str, pauses
    )
    log_by_habit = {row["habit_id"]: row for row in today_logs}

    tasks = _attach_habit_streaks(today_habits, all_logs, pauses, today_str)
    for task in tasks:
        log = log_by_habit.get(task["id"])
        task["status"] = log["status"] if log else "pending"

    if hasattr(daily_planner, "get_daily_focus"):
        focus = daily_planner.get_daily_focus(tasks)
    elif hasattr(daily_planner, "select_focus_habit"):
        focus = daily_planner.select_focus_habit(tasks)
    else:
        focus = next(
            (task for task in tasks if task.get("is_focus")),
            tasks[0] if tasks else None,
        )

    grouped = daily_planner.group_by_time_of_day(
        tasks, current_hour, focus_habit=focus
    )
    raw_groups = grouped.get("groups", {})
    if isinstance(raw_groups, dict):
        groups = [
            {**period, "tasks": raw_groups.get(period["id"], [])}
            for period in PERIODS
        ]
    else:
        groups = raw_groups

    if hasattr(daily_planner, "get_daily_progress"):
        progress = daily_planner.get_daily_progress(tasks, today_logs)
    elif hasattr(daily_planner, "calculate_daily_progress"):
        progress = daily_planner.calculate_daily_progress(tasks, today_logs)
    else:
        done_count = sum(
            1 for task in tasks if task["status"] in ("done", "minimum")
        )
        progress = {"completed": done_count, "total": len(tasks)}

    return {
        "tasks": tasks,
        "focus": focus,
        "groups": groups,
        "completed": progress.get("completed", 0),
        "total": progress.get("total", len(tasks)),
        "current_period": grouped.get(
            "current_period", daily_planner.get_current_period(current_hour)
        ),
    }


def _build_stats(effective_habits, all_logs, pauses, today_value):
    """Считает общую серию и статистику за последние 7 дней."""
    today_str = today_value.isoformat()
    week_start_str = (today_value - timedelta(days=6)).isoformat()

    overall = streak_calculator.calculate_overall_streak(
        effective_habits, all_logs, pauses, today_str
    )
    weekly = statistics_heatmap.get_weekly_stats(
        effective_habits, all_logs, pauses, week_start_str
    )
    return {
        "streak": overall.get("current_streak", 0),
        "longest": overall.get(
            "best_streak", overall.get("longest_streak", 0)
        ),
        "completed": weekly.get("completed", 0),
        "planned": weekly.get("planned", 0),
        "minimums": weekly.get("minimums", 0),
        "completion_rate": weekly.get("completion_rate", 0),
    }


def _find_schedule_recommendation(effective_habits, all_logs, pauses, today_str):
    """Подбирает первую актуальную рекомендацию по нагрузке (ФТ-3.4)."""
    active_habits = [
        habit for habit in effective_habits if habit.get("is_active", True)
    ]
    for habit in sorted(active_habits, key=lambda h: not h.get("is_focus")):
        analysis = schedule_adapter.analyze_habit_load(
            habit, all_logs, today_date=today_str, pauses=pauses
        )
        if analysis.get("needs_adaptation") and analysis.get("recommendation"):
            return {
                **analysis["recommendation"],
                "habit_id": habit["id"],
                "habit_name": habit["name"],
            }
    return None


def _date_label(value):
    return (
        f"{WEEKDAY_NAMES[value.weekday()]}, "
        f"{value.day} {MONTH_NAMES[value.month - 1]}"
    )


def _render_habit_form(form, errors=None, status=200):
    habits = database.get_user_habits(g.user["id"])
    templates = load_json_data("templates.json", [])
    limit_info = habits_manager.check_habit_limit(habits)
    reached_limit = bool(
        limit_info.get("warning")
        or limit_info.get("exceeded")
        or (limit_info.get("allowed") is False)
    )
    limit_warning = reached_limit and not form.get("id")
    return render_template(
        "habit_form.html",
        active="habits",
        form=form,
        errors=errors or [],
        templates=templates,
        limit_warning=limit_warning,
        limit_message=limit_info.get("message", "") if limit_warning else "",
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
        "days": [],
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
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_REFRESH_EACH_REQUEST=True,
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
        now = current_time()
        today_value = now.date()
        today_str = today_value.isoformat()
        user_id = g.user["id"]

        habits = database.get_user_habits(user_id)
        all_logs = database.get_user_logs(user_id)
        today_logs = [
            row for row in all_logs
            if str(row.get("log_date") or "")[:10] == today_str
        ]
        pauses = database.get_user_pauses(user_id)
        settings = database.get_user_schedule(user_id)
        paused = pause_manager.is_date_paused(today_str, pauses)
        effective_habits = _with_effective_days(habits, settings["work_days"])

        plan = _build_daily_plan(
            effective_habits, all_logs, today_logs, pauses, today_str, now.hour
        )
        logs = {row["habit_id"]: row["status"] for row in today_logs}

        soft_habit_id = session.get("soft_habit_id")
        if session.get("soft_habit_date") != today_str:
            session.pop("soft_habit_id", None)
            soft_habit_id = None
        if soft_habit_id not in {habit["id"] for habit in plan["tasks"]}:
            soft_habit_id = None
            session.pop("soft_habit_id", None)

        stats = _build_stats(effective_habits, all_logs, pauses, today_value)

        tips = load_json_data("daily_tips.json", [])
        tip = miss_support.get_daily_tip(tips, today_str) if tips else {
            "title": "Начни с малого",
            "text": "Небольшие действия легче повторять регулярно.",
            "footnote": "Меньше давления, больше заботы",
        }
        period_now = plan["current_period"]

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
            current_period=period_now,
            greeting={
                "morning": "Доброе утро",
                "day": "Добрый день",
                "evening": "Добрый вечер",
            }.get(period_now, "Добрый день"),
        )

    @app.get("/habits")
    @login_required
    def habits():
        user_id = g.user["id"]
        today_str = current_date().isoformat()
        selected_arg = request.args.get("type", "all")

        raw_habits = database.get_user_habits(user_id)
        all_logs = database.get_user_logs(user_id)
        pauses = database.get_user_pauses(user_id)
        settings = database.get_user_schedule(user_id)

        filtered = habits_manager.filter_and_sort_habits(
            raw_habits, selected_arg
        )
        visible_habits = filtered["habits"]

        # Считаем серии с учётом рабочих дней, но в карточке сохраняем личные days привычки
        effective_by_id = {
            item["id"]: item
            for item in _with_effective_days(visible_habits, settings["work_days"])
        }
        enriched_effective = {
            item["id"]: item
            for item in _attach_habit_streaks(
                list(effective_by_id.values()), all_logs, pauses, today_str
            )
        }
        items = []
        for habit in visible_habits:
            card = dict(habit)
            calc = enriched_effective.get(habit["id"], {})
            card["streak"] = calc.get("streak", 0)
            card["clean_days"] = calc.get("clean_days", 0)
            items.append(card)

        return render_template(
            "habits.html",
            active="habits",
            habits=items,
            selected=filtered["selected"],
            counts=filtered["counts"],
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
                errors.append(
                    f"Поле «{labels[key]}» должно быть не длиннее {limit} символов."
                )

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
        existing = None
        raw_id = request.form.get("id", "").strip()
        if raw_id:
            try:
                habit_id = int(raw_id)
            except ValueError:
                abort(400, description="Некорректный идентификатор привычки.")
            existing = database.get_habit_by_id(habit_id, g.user["id"])
            if existing is None:
                abort(404)
            form["id"] = habit_id

        if existing:
            form["icon"] = existing["icon"]
            form["color"] = existing["color"]
        else:
            form["icon"] = "sprout" if form["type"] == "replacement" else "leaf"
            form["color"] = "rose" if form["type"] == "replacement" else "sage"

        if errors:
            return _render_habit_form(form, errors, 400)

        saved_id = database.save_habit(g.user["id"], form)
        if saved_id is None:
            abort(404)

        flash(
            "Привычка обновлена." if form.get("id")
            else "Новая привычка добавлена. Начни с малого!",
            "success"
        )
        return redirect(url_for("habits"), code=303)

    @app.post("/habits/<int:habit_id>/delete")
    @login_required
    def delete_habit(habit_id):
        user_id = g.user["id"]
        habit = database.get_habit_by_id(habit_id, user_id)
        if habit is None:
            abort(404)

        deleted = database.delete_habit(habit_id, user_id)
        if not deleted:
            abort(404)

        if session.get("soft_habit_id") == habit_id:
            session.pop("soft_habit_id", None)
            session.pop("soft_habit_date", None)

        flash(f"Привычка «{habit['name']}» удалена.", "info")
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
        if pause_manager.is_date_paused(today_str, pauses):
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
        today_value = current_date()
        today_str = today_value.isoformat()
        tomorrow_str = (today_value + timedelta(days=1)).isoformat()

        settings = database.get_user_schedule(user_id)
        pauses = database.get_user_pauses(user_id)
        habits = database.get_user_habits(user_id)
        all_logs = database.get_user_logs(user_id)

        visible = pause_manager.get_visible_pause(pauses, today_str)
        active_now = bool(
            visible
            and visible["start_date"] <= today_str < visible["end_date"]
        )
        planned = bool(visible and visible["start_date"] > today_str)
        is_today_only = bool(
            visible
            and visible["start_date"] == today_str
            and visible["end_date"] == tomorrow_str
        )
        schedule_data = {
            **settings,
            "days": settings["work_days"],
            "pause_active": active_now,
            "pause_planned": planned,
            "duration": "today" if (not visible or is_today_only) else "dates",
            "start": visible["start_date"] if visible else "",
            "end": visible["end_date"] if visible else "",
        }
        effective_habits = _with_effective_days(habits, settings["work_days"])
        recommendation = _find_schedule_recommendation(
            effective_habits, all_logs, pauses, today_str
        )
        return render_template(
            "schedule.html",
            active="habits",
            schedule=schedule_data,
            errors=[],
            recommendation=recommendation,
        )

    @app.post("/schedule/save")
    @login_required
    def save_schedule():
        user_id = g.user["id"]
        today_str = current_date().isoformat()
        intent = request.form.get("intent", "save")
        if intent not in ("save", "pause", "resume"):
            abort(400, description="Неизвестное действие с расписанием.")

        if intent == "resume":
            database.deactivate_pauses(user_id, today_str)
            flash("Пауза завершена. Возвращайся в комфортном темпе.", "success")
            return redirect(url_for("schedule"), code=303)

        raw_days = request.form.getlist("days")
        try:
            work_days = sorted({int(value) for value in raw_days})
        except (TypeError, ValueError):
            work_days = []
        reminders = request.form.get("reminders") == "on"

        if not work_days or any(day not in range(7) for day in work_days):
            schedule_data = {
                "work_days": [],
                "days": [],
                "reminders": reminders,
                "pause_active": False,
                "pause_planned": False,
                "duration": request.form.get("duration", "today"),
                "start": request.form.get("start", ""),
                "end": request.form.get("end", ""),
            }
            return render_template(
                "schedule.html",
                active="habits",
                schedule=schedule_data,
                errors=[
                    "Оставь хотя бы один рабочий день. Для полного отдыха включи паузу."
                ],
                recommendation=None,
            ), 400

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
                    **settings,
                    "days": settings["work_days"],
                    "pause_active": False,
                    "pause_planned": False,
                    "duration": request.form.get("duration", "today"),
                    "start": request.form.get("start", ""),
                    "end": request.form.get("end", ""),
                }
                return render_template(
                    "schedule.html",
                    active="habits",
                    schedule=schedule_data,
                    errors=[result["error"]],
                    recommendation=None,
                ), 400

            database.save_user_schedule(user_id, work_days, reminders)
            database.create_pause(
                user_id, result["start_date"], result["end_date"], today_str
            )
            flash(
                "Пауза сохранена. История предыдущих дней остаётся на месте.",
                "success",
            )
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
            (
                row.get("reason")
                for row in today_logs
                if row["status"] == "skipped" and row.get("reason")
            ),
            None,
        )
        habits = database.get_user_habits(user_id)
        focus = next(
            (habit for habit in habits if habit.get("is_focus")),
            habits[0] if habits else None,
        )
        soft_step = miss_support.get_soft_next_step(focus) if focus else None
        selected_detail = next(
            (item for item in reasons if item["id"] == selected),
            next((item for item in reasons if item["id"] == "other"), None),
        )
        return render_template(
            "support.html",
            active="support",
            reasons=reasons,
            selected_reason=selected,
            selected_advice=selected_detail,
            focus=focus,
            soft_step=soft_step,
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
            habits[0] if habits else None,
        )
        if focus is None:
            flash(
                "Сначала добавь привычку — тогда мы подберём мягкий шаг.",
                "info",
            )
            return redirect(url_for("habits"), code=303)

        today_str = current_date().isoformat()
        checked = miss_support.record_miss_reason(
            focus["id"], today_str, reason
        )
        if isinstance(checked, dict) and checked.get("is_valid") is False:
            abort(400, description="Не удалось сохранить причину пропуска.")

        today_logs = database.get_user_logs(user_id, today_str, today_str)
        focus_log = next(
            (row for row in today_logs if row["habit_id"] == focus["id"]),
            None,
        )
        if focus_log and focus_log["status"] in ("done", "minimum"):
            flash("Фокус дня уже выполнен — сегодня всё получилось.", "info")
            return redirect(url_for("today"), code=303)

        if action == "step":
            if focus_log and focus_log["status"] == "skipped":
                database.delete_habit_log(user_id, focus["id"], today_str)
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
            flash(
                "Сегодня можно выдохнуть. Пропуск сохранён без штрафов.", "info"
            )
        return redirect(url_for("today"), code=303)

    @app.get("/statistics")
    @login_required
    def statistics():
        user_id = g.user["id"]
        today_value = current_date()
        habits = database.get_user_habits(user_id)
        all_logs = database.get_user_logs(user_id)
        pauses = database.get_user_pauses(user_id)
        settings = database.get_user_schedule(user_id)

        effective_habits = _with_effective_days(habits, settings["work_days"])
        stats = _build_stats(effective_habits, all_logs, pauses, today_value)
        year, month = today_value.year, today_value.month
        heatmap = statistics_heatmap.build_heatmap_matrix(
            year, month, effective_habits, all_logs, pauses
        )
        return render_template(
            "statistics.html",
            active="statistics",
            stats=stats,
            habits=habits,
            logs=all_logs,
            pauses=pauses,
            heatmap=heatmap,
            days=DAYS,
            month_name=MONTH_NAMES[month - 1].capitalize(),
            month_year=year,
        )

    @app.get("/team")
    @login_required
    def team():
        """Показывает участников команды проекта."""
        return render_template("team.html", active="team")

    @app.get("/settings")
    @login_required
    def settings():
        return render_template(
            "settings.html",
            active="settings",
            habit_count=len(database.get_user_habits(g.user["id"])),
            demo_mode=False,
        )

    def render_error(error, code, message=None):
        defaults = {
            400: "Запрос заполнен некорректно. Проверь данные и попробуй ещё раз.",
            404: "Похоже, такой страницы или привычки нет.",
            405: "Это действие недоступно для выбранного адреса.",
            500: "Что-то пошло не так на нашей стороне. Попробуй ещё раз позже.",
        }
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
        return render_error(
            error, 500, "Что-то пошло не так на нашей стороне. Попробуй ещё раз позже."
        )

    @app.errorhandler(413)
    def request_too_large(error):
        return render_error(
            error, 413, "Форма слишком большая. Уменьши объём данных и попробуй ещё раз."
        )

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "5000")),
        debug=False
    )
