"""statistics_heatmap: недельная статистика и тепловая карта."""

import calendar
from datetime import date, timedelta

DONE_STATUSES = ("done", "minimum")


def _is_date_paused(day, pauses):
    """True, если день попадает в активную паузу: start <= day < end."""
    if not pauses:
        return False
    for pause in pauses:
        if not pause.get("is_active"):
            continue
        if not pause.get("start_date") or not pause.get("end_date"):
            continue
        start_day = date.fromisoformat(str(pause["start_date"])[:10])
        end_day = date.fromisoformat(str(pause["end_date"])[:10])
        if start_day <= day < end_day:
            return True
    return False


def _get_planned_ids(day, habits):
    """Множество id активных привычек, запланированных на day с учётом created_at."""
    weekday = day.weekday()
    planned_ids = set()
    for habit in habits:
        if not habit.get("is_active", True):
            continue
        created_at = habit.get("created_at")
        if created_at and date.fromisoformat(str(created_at)[:10]) > day:
            continue
        if weekday in habit.get("days", []):
            planned_ids.add(habit.get("id"))
    return planned_ids


def _get_level(planned, completed):
    """Уровень закраски клетки от 0 до 4."""
    if planned == 0 or completed == 0:
        return 0

    ratio = completed / planned
    if ratio <= 0.33:
        return 1
    elif ratio <= 0.66:
        return 2
    elif ratio < 1.0:
        return 3
    else:
        return 4


def get_weekly_stats(habits, logs, pauses, week_start_date):
    """Считает статистику за 7 дней, начиная с week_start_date."""
    week_start = date.fromisoformat(str(week_start_date)[:10])

    planned_by_date = {}
    planned = 0
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        day_key = day.isoformat()
        if _is_date_paused(day, pauses):
            planned_by_date[day_key] = set()
        else:
            ids = _get_planned_ids(day, habits)
            planned_by_date[day_key] = ids
            planned += len(ids)

    status_by_pair = {}
    for log in logs:
        log_date = str(log.get("log_date") or "")[:10]
        habit_id = log.get("habit_id")
        if habit_id not in planned_by_date.get(log_date, set()):
            continue
        status = log.get("status")
        if status not in DONE_STATUSES:
            continue
        pair = (habit_id, log_date)
        if status_by_pair.get(pair) != "done":
            status_by_pair[pair] = status

    completed = len(status_by_pair)
    minimums = sum(1 for status in status_by_pair.values() if status == "minimum")
    completion_rate = round(completed / planned * 100) if planned > 0 else 0

    return {
        "planned": planned,
        "completed": completed,
        "minimums": minimums,
        "completion_rate": completion_rate,
    }


def build_heatmap_matrix(year, month, habits, logs, pauses):
    """Строит матрицу недель месяца для тепловой карты."""
    done_ids_by_date = {}
    minimum_ids_by_date = {}
    for log in logs:
        status = log.get("status")
        if status in DONE_STATUSES and log.get("log_date"):
            log_date = str(log["log_date"])[:10]
            habit_id = log.get("habit_id")
            done_ids_by_date.setdefault(log_date, set()).add(habit_id)
            if status == "minimum":
                minimum_ids_by_date.setdefault(log_date, set()).add(habit_id)

    matrix = []
    for week in calendar.monthcalendar(year, month):
        week_row = []
        for day_number in week:
            if day_number == 0:
                week_row.append({"day": 0, "level": 0})
                continue

            day = date(year, month, day_number)
            day_key = day.isoformat()
            is_paused = _is_date_paused(day, pauses)

            if is_paused:
                planned_ids = set()
            else:
                planned_ids = _get_planned_ids(day, habits)

            planned = len(planned_ids)
            completed = len(done_ids_by_date.get(day_key, set()) & planned_ids)
            minimums = len(minimum_ids_by_date.get(day_key, set()) & planned_ids)

            week_row.append({
                "day": day_number,
                "date": day_key,
                "planned": planned,
                "completed": completed,
                "minimums": minimums,
                "is_paused": is_paused,
                "level": _get_level(planned, completed),
            })
        matrix.append(week_row)

    return matrix

if __name__ == "__main__":
    sample_habits = [
        {"id": 1, "name": "Читать", "days": [0, 1, 2, 3, 4], "is_active": True},
    ]
    sample_pauses = [{"start_date": "2026-11-09", "end_date": "2026-11-11", "is_active": True}]
    sample_logs = [
        {"habit_id": 1, "log_date": "2026-11-05", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-11", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-12", "status": "minimum", "reason": None},
    ]

    # Неделя с 9 ноября: 9 и 10 на паузе, в плане остаются ср, чт, пт
    stats = get_weekly_stats(sample_habits, sample_logs, sample_pauses, "2026-11-09")
    assert stats["planned"] == 3
    assert stats["completed"] == 2 and stats["minimums"] == 1
    assert stats["completion_rate"] == 67
    assert get_weekly_stats([], [], [], "2026-11-09")["completion_rate"] == 0

    # Ноябрь 2026: ровно 30 реальных дней и пустые клетки
    matrix = build_heatmap_matrix(2026, 11, sample_habits, sample_logs, sample_pauses)
    real_days = 0
    for week in matrix:
        assert len(week) == 7
        for cell in week:
            if cell["day"] != 0:
                real_days += 1
    assert real_days == 30
    assert matrix[0][0] == {"day": 0, "level": 0}

    # 5 ноября (четверг): выполнено 1 из 1
    assert matrix[1][3]["day"] == 5 and matrix[1][3]["level"] == 4
    # 9 ноября на паузе, 11 ноября (день возобновления) уже нет
    assert matrix[2][0]["is_paused"] is True and matrix[2][0]["planned"] == 0
    assert matrix[2][2]["is_paused"] is False and matrix[2][2]["planned"] == 1

    # Границы уровней 0..4
    assert _get_level(0, 0) == 0 and _get_level(3, 0) == 0
    assert _get_level(4, 1) == 1
    assert _get_level(2, 1) == 2
    assert _get_level(4, 3) == 3
    assert _get_level(2, 2) == 4

    print("OK: statistics_heatmap прошёл проверку!")
