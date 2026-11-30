"""streak_calculator: серии выполнений и чистые дни."""

from datetime import date, timedelta

DONE_STATUSES = ("done", "minimum")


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


def _collect_statuses(habit_id, logs):
    """Собирает словарь {дата: статус} для одной привычки."""
    statuses = {}
    for log in logs:
        if log.get("habit_id") != habit_id or not log.get("log_date"):
            continue
        log_date = str(log["log_date"])[:10]
        if statuses.get(log_date) in DONE_STATUSES:
            continue
        statuses[log_date] = log.get("status")
    return statuses


def _get_start_day(habit, statuses, today):
    """С какого дня считать: дата создания или самый ранний лог."""
    created_day = _parse_date(habit.get("created_at"))
    if created_day is not None:
        return created_day

    start_day = today
    for log_date in statuses:
        log_day = _parse_date(log_date)
        if log_day is not None and log_day < start_day:
            start_day = log_day
    return start_day
    

def _classify_day(day, today, habit_days, statuses, pauses):
    """Возвращает вид дня: 'done', 'neutral' или 'miss'."""
    status = statuses.get(day.isoformat())

    # done и minimum продлевают серию
    if status in DONE_STATUSES:
        return "done"
    # День на паузе серию не обнуляет
    if _is_date_paused(day, pauses):
        return "neutral"
    # Выходной день расписания серию не обнуляет
    if day.weekday() not in habit_days:
        return "neutral"
    # Неотмеченное "сегодня" не сбрасывает вчерашнюю серию
    if status is None and day == today:
        return "neutral"
    # Остался пропуск: skipped, relapse или нет отметки
    return "miss"


def calculate_habit_streak(habit, logs, pauses, today_date):
    """Считает текущую и лучшую серию привычки."""
    today = date.fromisoformat(today_date)
    habit_days = habit.get("days", [])
    statuses = _collect_statuses(habit.get("id"), logs)
    start_day = _get_start_day(habit, statuses, today)

    # Текущая серия: идём от сегодня назад до первого пропуска
    current_streak = 0
    day = today
    while day >= start_day:
        kind = _classify_day(day, today, habit_days, statuses, pauses)
        if kind == "done":
            current_streak += 1
        elif kind == "miss":
            break
        day = day - timedelta(days=1)

    # Лучшая серия: идём от начала вперёд и запоминаем максимум
    best_streak = 0
    running_streak = 0
    day = start_day
    while day <= today:
        kind = _classify_day(day, today, habit_days, statuses, pauses)
        if kind == "done":
            running_streak += 1
            if running_streak > best_streak:
                best_streak = running_streak
        elif kind == "miss":
            running_streak = 0
        day = day + timedelta(days=1)

    return {"current_streak": current_streak, "best_streak": best_streak}


def calculate_clean_days(habit, logs, today_date):
    """Считает чистые дни после последнего срыва и лучший чистый интервал."""
    today = date.fromisoformat(today_date)
    created_day = _parse_date(habit.get("created_at"))

    relapse_set = set()
    for log in logs:
        if log.get("habit_id") != habit.get("id"):
            continue
        if log.get("status") != "relapse":
            continue
        relapse_day = _parse_date(log.get("log_date"))
        if relapse_day is None or relapse_day > today:
            continue
        if created_day is not None and relapse_day < created_day:
            continue
        relapse_set.add(relapse_day)
    relapse_days = sorted(relapse_set)

    # Срывов не было — считаем от даты создания
    if len(relapse_days) == 0:
        clean_days = 0
        if created_day is not None:
            clean_days = (today - created_day).days
        if clean_days < 0:
            clean_days = 0
        return {"clean_days": clean_days, "best_clean_streak": clean_days}

    # Чистые дни после последнего срыва
    clean_days = (today - relapse_days[-1]).days
    best_clean_streak = clean_days

    # Интервал от создания до первого срыва
    if created_day is not None:
        first_gap = (relapse_days[0] - created_day).days
        if first_gap > best_clean_streak:
            best_clean_streak = first_gap

    # Интервалы между соседними срывами
    for index in range(1, len(relapse_days)):
        gap = (relapse_days[index] - relapse_days[index - 1]).days - 1
        if gap > best_clean_streak:
            best_clean_streak = gap

    return {"clean_days": clean_days, "best_clean_streak": best_clean_streak}


def calculate_overall_streak(habits, logs, pauses, today_date):
    """Считает общую текущую и лучшую серию по всем активным привычкам."""
    today = _parse_date(today_date)
    active_habits = [h for h in habits if h.get("is_active", True)]
    if not active_habits or today is None:
        return {"current_streak": 0, "best_streak": 0}

    active_ids = {h.get("id") for h in active_habits}

    done_dates = set()
    earliest_log = None
    for log in logs:
        if log.get("habit_id") not in active_ids:
            continue
        log_day = _parse_date(log.get("log_date"))
        if log_day is None:
            continue
        if earliest_log is None or log_day < earliest_log:
            earliest_log = log_day
        if log.get("status") in DONE_STATUSES:
            done_dates.add(log_day)

    start_day = today
    for habit in active_habits:
        created_day = _parse_date(habit.get("created_at"))
        if created_day is not None and created_day < start_day:
            start_day = created_day
    if earliest_log is not None and earliest_log < start_day:
        start_day = earliest_log

    def classify_overall_day(day):
        if day in done_dates:
            return "done"
        if _is_date_paused(day, pauses):
            return "neutral"

        weekday = day.weekday()
        has_scheduled = False
        for habit in active_habits:
            created_day = _parse_date(habit.get("created_at"))
            if created_day is not None and created_day > day:
                continue
            if weekday in habit.get("days", []):
                has_scheduled = True
                break

        if not has_scheduled or day == today:
            return "neutral"
        return "miss"

    current_streak = 0
    day = today
    while day >= start_day:
        kind = classify_overall_day(day)
        if kind == "done":
            current_streak += 1
        elif kind == "miss":
            break
        day = day - timedelta(days=1)

    best_streak = 0
    running_streak = 0
    day = start_day
    while day <= today:
        kind = classify_overall_day(day)
        if kind == "done":
            running_streak += 1
            if running_streak > best_streak:
                best_streak = running_streak
        elif kind == "miss":
            running_streak = 0
        day = day + timedelta(days=1)

    return {"current_streak": current_streak, "best_streak": best_streak}


if __name__ == "__main__":
    sample_habit = {
        "id": 1, "name": "Читать", "type": "useful", "days": [0, 1, 2, 3, 4],
        "is_focus": True, "is_active": True, "created_at": "2026-11-01",
    }
    sample_logs = [
        {"habit_id": 1, "log_date": "2026-11-05", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-06", "status": "minimum", "reason": None},
        # 7 и 8 ноября — суббота и воскресенье, 9 ноября — пауза
        {"habit_id": 1, "log_date": "2026-11-10", "status": "done", "reason": None},
    ]
    sample_pauses = [{"start_date": "2026-11-09", "end_date": "2026-11-10", "is_active": True}]

    # Пример из ТЗ: minimum, выходные и пауза не рвут серию
    res = calculate_habit_streak(sample_habit, sample_logs, sample_pauses, "2026-11-10")
    assert res["current_streak"] == 3, f"Ожидали 3, получили {res}"
    assert res["best_streak"] == 3

    # Неотмеченное "сегодня" (понедельник 9 ноября) не сбрасывает серию
    res = calculate_habit_streak(sample_habit, sample_logs[:2], [], "2026-11-09")
    assert res["current_streak"] == 2

    # День возобновления (d == end) уже не пауза: 10 ноября — пропуск
    logs_with_gap = sample_logs[:2] + [
        {"habit_id": 1, "log_date": "2026-11-11", "status": "done", "reason": None},
    ]
    res = calculate_habit_streak(sample_habit, logs_with_gap, sample_pauses, "2026-11-11")
    assert res["current_streak"] == 1

    # Привычка без логов
    assert calculate_habit_streak(sample_habit, [], [], "2026-11-10")["current_streak"] == 0

    # Чистые дни
    bad_habit = {"id": 2, "type": "replacement", "created_at": "2026-11-01"}
    relapse_logs = [{"habit_id": 2, "log_date": "2026-11-05", "status": "relapse", "reason": None}]
    assert calculate_clean_days(bad_habit, relapse_logs, "2026-11-10")["clean_days"] == 5
    assert calculate_clean_days(bad_habit, relapse_logs, "2026-11-05")["clean_days"] == 0
    assert calculate_clean_days(bad_habit, [], "2026-11-10")["clean_days"] == 9

    print("OK: streak_calculator прошёл проверку!")
