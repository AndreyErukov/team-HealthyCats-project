"""schedule_adapter: автокорректировка расписания привычки."""

from datetime import date, timedelta

WINDOW_DAYS = 14
DONE_STATUSES = ("done", "minimum")
MISS_STATUSES = ("skipped", "relapse")

# Названия дней для заголовка ("Убрать пятницу...")
WEEKDAY_ACCUSATIVE = [
    "понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье",
]
# Названия дней для причины ("по пятницам...")
WEEKDAY_PLURAL = [
    "понедельникам", "вторникам", "средам", "четвергам", "пятницам", "субботам", "воскресеньям",
]


def _parse_date(value):
    """Безопасно парсит дату YYYY-MM-DD или YYYY-MM-DD HH:MM:SS."""
    if not value:
        return None
    return date.fromisoformat(str(value)[:10])


def _is_date_paused(day, pauses):
    """True, если день попадает в активную паузу: start <= day < end."""
    if not pauses:
        return False
    for pause in pauses:
        if not pause.get("is_active"):
            continue
        start_day = _parse_date(pause.get("start_date"))
        end_day = _parse_date(pause.get("end_date"))
        if start_day is not None and end_day is not None and start_day <= day < end_day:
            return True
    return False


def _clean_days(days):
    """Убирает дубликаты и некорректные номера дней недели."""
    unique_days = set()
    for weekday in days or []:
        if isinstance(weekday, int) and not isinstance(weekday, bool) and 0 <= weekday < 7:
            unique_days.add(weekday)
    return sorted(unique_days)


def _build_day_kinds(habit, recent_logs, today, pauses=None):
    """Для каждого дня окна определяет вид: done, minimum, miss или empty."""
    # Словарь {дата: статус} для этой привычки
    statuses = {}
    for log in recent_logs:
        if log.get("habit_id") != habit.get("id") or not log.get("log_date"):
            continue
        log_date = str(log["log_date"])[:10]
        if statuses.get(log_date) in DONE_STATUSES:
            continue
        statuses[log_date] = log.get("status")

    # Окно: 14 дней до today включительно, но не раньше даты создания
    window_start = today - timedelta(days=WINDOW_DAYS - 1)
    created_day = _parse_date(habit.get("created_at"))
    if created_day is not None and created_day > window_start:
        window_start = created_day

    habit_days = _clean_days(habit.get("days", []))
    day_kinds = []
    day = window_start
    while day <= today:
        status = statuses.get(day.isoformat())
        is_scheduled = day.weekday() in habit_days

        if status == "done":
            kind = "done"
        elif status == "minimum":
            kind = "minimum"
        elif _is_date_paused(day, pauses):
            kind = "empty"
        elif status in MISS_STATUSES:
            kind = "miss"
        elif is_scheduled and day != today:
            # Нет отметки в запланированный день (сегодня ещё не закончилось)
            kind = "miss"
        else:
            kind = "empty"

        day_kinds.append({"day": day, "kind": kind})
        day = day + timedelta(days=1)

    return day_kinds


def _has_three_misses_in_row(day_kinds):
    """Правило 1: есть ли 3 пропуска подряд."""
    misses_in_row = 0
    for item in day_kinds:
        if item["kind"] == "miss":
            misses_in_row += 1
            if misses_in_row >= 3:
                return True
        elif item["kind"] == "done" or item["kind"] == "minimum":
            misses_in_row = 0
    return False


def _find_heavy_weekday(habit_days, day_kinds):
    """Правило 2: день недели с 2+ пропусками и без выполнений."""
    # Последний оставшийся день убирать нельзя
    if len(habit_days) <= 1:
        return None

    for weekday in habit_days:
        misses = 0
        completions = 0
        for item in day_kinds:
            if item["day"].weekday() != weekday:
                continue
            if item["kind"] == "miss":
                misses += 1
            elif item["kind"] == "done" or item["kind"] == "minimum":
                completions += 1

        if misses >= 2 and completions == 0:
            return weekday

    return None


def _is_minimum_too_often(day_kinds):
    """Правило 3: выполнений не меньше 4 и минимумов строго больше 60%."""
    completions = 0
    minimums = 0
    for item in day_kinds:
        if item["kind"] == "done":
            completions += 1
        elif item["kind"] == "minimum":
            completions += 1
            minimums += 1

    if completions < 4:
        return False
    return minimums / completions > 0.6


def analyze_habit_load(habit, recent_logs, today_date=None, pauses=None):
    """Проверяет три правила по порядку и возвращает первую рекомендацию."""
    today = _parse_date(today_date) if today_date else date.today()
    habit_days = _clean_days(habit.get("days", []))
    day_kinds = _build_day_kinds(habit, recent_logs, today, pauses=pauses)

    recommendation = None

    if _has_three_misses_in_row(day_kinds):
        recommendation = {
            "type": "suggest_pause",
            "title": "Поставить привычку на паузу?",
            "reason": "За последние две недели было три или больше пропусков подряд.",
            "remove_day": None,
            "suggested_days": None,
        }
    else:
        heavy_day = _find_heavy_weekday(habit_days, day_kinds)
        if heavy_day is not None:
            # Новое расписание без тяжёлого дня (исходный список не меняем)
            suggested_days = []
            for weekday in habit_days:
                if weekday != heavy_day:
                    suggested_days.append(weekday)

            recommendation = {
                "type": "remove_weekday",
                "title": f"Убрать {WEEKDAY_ACCUSATIVE[heavy_day]} из расписания?",
                "reason": f"За последние две недели по {WEEKDAY_PLURAL[heavy_day]} не было выполнений.",
                "remove_day": heavy_day,
                "suggested_days": suggested_days,
            }
        elif _is_minimum_too_often(day_kinds):
            recommendation = {
                "type": "lower_regular_step",
                "title": "Упростить обычный шаг?",
                "reason": "За последние две недели чаще получался минимум, чем обычный шаг.",
                "remove_day": None,
                "suggested_days": None,
            }

    return {
        "habit_id": habit.get("id"),
        "needs_adaptation": recommendation is not None,
        "recommendation": recommendation,
    }


def _make_logs(habit_id, dates, status):
    """Помощник для проверок: делает логи с одним статусом."""
    logs = []
    for log_date in dates:
        logs.append({"habit_id": habit_id, "log_date": log_date, "status": status, "reason": None})
    return logs


if __name__ == "__main__":
    sample_habit = {"id": 1, "name": "Читать", "days": [0, 1, 2, 3, 4], "created_at": "2026-11-01 12:00:00"}
    today_date = "2026-11-15"  # воскресенье, окно 2–15 ноября

    # Правило 1: логов нет, пропуски подряд (приоритет выше remove_weekday)
    res = analyze_habit_load(sample_habit, [], today_date)
    assert res["needs_adaptation"] is True
    assert res["recommendation"]["type"] == "suggest_pause"
    assert res["recommendation"]["remove_day"] is None

    # Пауза на весь период не считается пропусками
    full_pause = [{"start_date": "2026-11-02", "end_date": "2026-11-16", "is_active": True}]
    assert analyze_habit_load(sample_habit, [], today_date, pauses=full_pause)["needs_adaptation"] is False

    # Правило 2: пн–чт выполнены, обе пятницы пропущены
    mon_to_thu = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05",
                  "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12"]
    res = analyze_habit_load(sample_habit, _make_logs(1, mon_to_thu, "done"), today_date)
    assert res["recommendation"]["type"] == "remove_weekday"
    assert res["recommendation"]["remove_day"] == 4
    assert res["recommendation"]["suggested_days"] == [0, 1, 2, 3]
    assert res["recommendation"]["title"] == "Убрать пятницу из расписания?"
    assert sample_habit["days"] == [0, 1, 2, 3, 4]

    # Правило 3: 10 выполнений, из них 7 минимумов (70%)
    done_dates = ["2026-11-02", "2026-11-03", "2026-11-04"]
    minimum_dates = ["2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10",
                     "2026-11-11", "2026-11-12", "2026-11-13"]
    mixed_logs = _make_logs(1, done_dates, "done") + _make_logs(1, minimum_dates, "minimum")
    res = analyze_habit_load(sample_habit, mixed_logs, today_date)
    assert res["recommendation"]["type"] == "lower_regular_step"

    # Последний оставшийся день недели убирать нельзя (даже если пришёл дубль)
    friday_habit = {"id": 2, "name": "Бассейн", "days": [4, 4], "created_at": ""}
    res = analyze_habit_load(friday_habit, [], today_date)
    assert res["needs_adaptation"] is False and res["recommendation"] is None

    # Все дни выполнены — рекомендаций нет
    all_dates = mon_to_thu + ["2026-11-06", "2026-11-13"]
    res = analyze_habit_load(sample_habit, _make_logs(1, all_dates, "done"), today_date)
    assert res["needs_adaptation"] is False

    print("OK: schedule_adapter прошёл проверку!")
