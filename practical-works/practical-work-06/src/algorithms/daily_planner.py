"""daily_planner: план на день, фокус и прогресс."""

from datetime import date

DONE_STATUSES = ("done", "minimum")


def _is_date_paused(day, pauses):
    """True, если день попадает в активную паузу: start <= day < end."""
    if pauses is None:
        return False
    for pause in pauses:
        if not pause.get("is_active"):
            continue
        start_day = date.fromisoformat(pause["start_date"])
        end_day = date.fromisoformat(pause["end_date"])
        if start_day <= day < end_day:
            return True
    return False


def get_today_habits(habits, today_date, pauses, global_work_days=None, include_paused=True):
    """Возвращает активные привычки, запланированные на today_date."""
    today = date.fromisoformat(today_date)
    weekday = today.weekday()

    # По умолчанию план виден и под баннером паузы
    if not include_paused and _is_date_paused(today, pauses):
        return []

    # Если заданы общие рабочие дни, сегодняшний день должен в них входить
    if global_work_days is not None and weekday not in global_work_days:
        return []

    today_habits = []
    for habit in habits:
        if not habit.get("is_active", True):
            continue
        if weekday in habit.get("days", []):
            today_habits.append(habit)
        created_at = habit.get("created_at")
        if created_at and str(created_at)[:10] > today_date[:10]:
            continue

    return today_habits


def get_daily_focus(today_habits):
    """Возвращает привычку-фокус дня или None."""
    if len(today_habits) == 0:
        return None

    for habit in today_habits:
        if habit.get("is_focus"):
            return habit

    # Фокус никто не отметил — берём первую привычку
    return today_habits[0]

def get_current_period(current_hour):
    """Возвращает текущий период суток: morning, day или evening."""
    if 5 <= current_hour < 12:
        return "morning"
    elif 12 <= current_hour < 18:
        return "day"
    else:
        return "evening"

def group_by_time_of_day(today_habits, current_hour, focus_habit=None):
    """Раскладывает привычки по утру, дню и вечеру."""
    current_period = get_current_period(current_hour)

    groups = {"morning": [], "day": [], "evening": []}

    focus_id = None
    if focus_habit is not None:
        focus_id = focus_habit.get("id")

    for habit in today_habits:
        # Фокус дня не дублируем в общем списке
        if focus_habit is not None and habit.get("id") == focus_id:
            continue

        period = habit.get("period")
        # Неизвестный период кладём в "день"
        if period not in groups:
            period = "day"
        groups[period].append(habit)

    return {"current_period": current_period, "groups": groups}


def get_daily_progress(today_habits, today_logs):
    """Считает, сколько сегодняшних привычек выполнено."""
    total = len(today_habits)

    today_ids = set()
    for habit in today_habits:
        today_ids.add(habit.get("id"))

    # Множество нужно, чтобы не посчитать одну привычку дважды
    completed_ids = set()
    for log in today_logs:
        if log.get("status") in DONE_STATUSES and log.get("habit_id") in today_ids:
            completed_ids.add(log.get("habit_id"))

    completed = len(completed_ids)

    # Защита от деления на ноль
    if total == 0:
        percent = 0
    else:
        percent = round(completed / total * 100)

    return {
        "completed": completed,
        "total": total,
        "percent": percent,
        "label": f"{completed} из {total} выполнено",
    }


if __name__ == "__main__":
    sample_habits = [
        {"id": 1, "name": "Читать", "period": "evening", "days": [0, 1, 2, 3, 4],
         "is_focus": True, "is_active": True},
        {"id": 2, "name": "Вода", "period": "morning", "days": [0, 1, 2, 3, 4, 5, 6],
         "is_focus": False, "is_active": True},
        {"id": 3, "name": "Архив", "period": "day", "days": [0, 1, 2, 3, 4, 5, 6],
         "is_focus": False, "is_active": False},
    ]
    sample_pauses = [{"start_date": "2026-11-09", "end_date": "2026-11-11", "is_active": True}]

    # 9 ноября 2026 — понедельник, 7 ноября — суббота
    monday_habits = get_today_habits(sample_habits, "2026-11-09", [])
    assert len(monday_habits) == 2
    assert len(get_today_habits(sample_habits, "2026-11-07", [])) == 1
    assert get_today_habits(sample_habits, "2026-11-07", [], global_work_days=[0, 1, 2, 3, 4]) == []
    assert len(get_today_habits(sample_habits, "2026-11-09", sample_pauses)) == 2
    assert get_today_habits(sample_habits, "2026-11-09", sample_pauses, include_paused=False) == []

    # Фокус
    focus = get_daily_focus(monday_habits)
    assert focus["id"] == 1
    assert get_daily_focus([]) is None

    # Группы: фокус не попадает в groups второй раз
    grouped = group_by_time_of_day(monday_habits, 8, focus)
    assert grouped["current_period"] == "morning"
    assert grouped["groups"]["evening"] == []
    assert len(grouped["groups"]["morning"]) == 1
    assert group_by_time_of_day([], 12)["current_period"] == "day"
    assert group_by_time_of_day([], 17)["current_period"] == "day"
    assert group_by_time_of_day([], 18)["current_period"] == "evening"

    # Прогресс: skipped не увеличивает completed, total == 0 не падает
    sample_logs = [
        {"habit_id": 1, "log_date": "2026-11-09", "status": "done", "reason": None},
        {"habit_id": 2, "log_date": "2026-11-09", "status": "skipped", "reason": "time"},
    ]
    progress = get_daily_progress(monday_habits, sample_logs)
    assert progress["completed"] == 1 and progress["percent"] == 50
    assert progress["label"] == "1 из 2 выполнено"
    assert get_daily_progress([], [])["percent"] == 0

    print("OK: daily_planner прошёл проверку!")
