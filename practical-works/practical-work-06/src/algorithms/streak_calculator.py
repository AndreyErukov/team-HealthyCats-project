"""streak_calculator: серии выполнений и чистые дни."""

from datetime import date, timedelta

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


def _collect_statuses(habit_id, logs):
    """Собирает словарь {дата: статус} для одной привычки."""
    statuses = {}
    for log in logs:
        if log.get("habit_id") != habit_id:
            continue
        log_date = log["log_date"]
        # Если за день уже есть выполнение, не затираем его
        if statuses.get(log_date) in DONE_STATUSES:
            continue
        statuses[log_date] = log.get("status")
    return statuses


def _get_start_day(habit, statuses, today):
    """С какого дня считать: дата создания или самый ранний лог."""
    created_at = habit.get("created_at")
    if created_at is not None:
        return date.fromisoformat(created_at)

    start_day = today
    for log_date in statuses:
        log_day = date.fromisoformat(log_date)
        if log_day < start_day:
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

    # Собираем даты срывов этой привычки не позже сегодняшнего дня
    relapse_days = []
    for log in logs:
        if log.get("habit_id") != habit.get("id"):
            continue
        if log.get("status") != "relapse":
            continue
        relapse_day = date.fromisoformat(log["log_date"])
        if relapse_day <= today:
            relapse_days.append(relapse_day)
    relapse_days.sort()

    created_day = None
    if habit.get("created_at") is not None:
        created_day = date.fromisoformat(habit["created_at"])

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