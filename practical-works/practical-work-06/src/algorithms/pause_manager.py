from datetime import datetime, timedelta


def is_date_paused(target_date, pauses):
    for pause in pauses:
        if pause.get("is_active") != 1:
            continue

        if pause["start_date"] <= target_date < pause["end_date"]:
            return True

    return False


def build_pause_range(duration, today_date, start="", end=""):
    if duration == "today":
        try:
            today = datetime.strptime(today_date, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return {
                "is_valid": False,
                "start_date": "",
                "end_date": "",
                "error": "Неверный формат сегодняшней даты."
            }

        return {
            "is_valid": True,
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=1)).isoformat(),
            "error": None
        }

    if duration == "dates":
        try:
            today = datetime.strptime(today_date, "%Y-%m-%d").date()
            start_date = datetime.strptime(start, "%Y-%m-%d").date()
            end_date = datetime.strptime(end, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return {
                "is_valid": False,
                "start_date": start if start is not None else "",
                "end_date": end if end is not None else "",
                "error": "Даты должны быть в формате YYYY-MM-DD."
            }

        if end_date <= start_date:
            return {
                "is_valid": False,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "error": "Дата возобновления должна быть позже даты начала."
            }

        if end_date <= today:
            return {
                "is_valid": False,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "error": "Нельзя запланировать паузу, которая целиком находится в прошлом."
            }
            
        if start_date < today - timedelta(days=7):
            return {
                "is_valid": False,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "error": "Начало паузы не может быть раньше, чем за неделю до сегодня.",
            }
            
        if end_date > today + timedelta(days=365):
            return {
                "is_valid": False,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "error": "Пауза не может длиться больше года.",
            }

        return {
            "is_valid": True,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "error": None
        }

    return {
        "is_valid": False,
        "start_date": "",
        "end_date": "",
        "error": "Неизвестный тип паузы."
    }


def get_visible_pause(pauses, today_date):
    """Вернуть текущую или ближайшую будущую активную паузу для интерфейса.

    Прошедшие, отменённые и записи с некорректными датами не показываются.
    Если текущей паузы нет, возвращается ближайшая запланированная.
    """
    try:
        today = datetime.strptime(today_date, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None

    upcoming = []

    for pause in pauses or []:
        if pause.get("is_active") != 1:
            continue

        try:
            start_date = datetime.strptime(
                pause.get("start_date"), "%Y-%m-%d"
            ).date()
            end_date = datetime.strptime(
                pause.get("end_date"), "%Y-%m-%d"
            ).date()
        except (TypeError, ValueError):
            continue

        if end_date <= start_date or end_date <= today:
            continue

        if start_date <= today:
            return pause

        upcoming.append((start_date, pause))

    if not upcoming:
        return None

    return min(upcoming, key=lambda item: item[0])[1]


def get_effective_days(habit_days, global_work_days):
    if global_work_days is None:
        return sorted(habit_days)

    return sorted(set(habit_days) & set(global_work_days))


if __name__ == "__main__":
    pauses = [
        {
            "start_date": "2026-11-09",
            "end_date": "2026-11-11",
            "is_active": 1
        }
    ]

    assert is_date_paused("2026-11-09", pauses) is True
    assert is_date_paused("2026-11-10", pauses) is True
    assert is_date_paused("2026-11-11", pauses) is False

    res = build_pause_range("today", "2026-11-09")
    assert res["is_valid"]
    assert res["end_date"] == "2026-11-10"

    res = build_pause_range(
        "dates",
        "2026-11-09",
        "2026-11-09",
        "2026-11-11"
    )
    assert res["is_valid"]

    res = build_pause_range(
        "dates",
        "2026-11-09",
        "2026-11-11",
        "2026-11-09"
    )
    assert not res["is_valid"]

    res = build_pause_range(
        "dates",
        "2026-11-09",
        "2026-11-01",
        "2026-11-09"
    )
    assert not res["is_valid"]

    assert build_pause_range("today", None)["is_valid"] is False
    assert build_pause_range("dates", "2026-11-09", None, None)["is_valid"] is False
    assert get_visible_pause(pauses, "2026-11-10") == pauses[0]
    assert get_visible_pause(pauses, "2026-11-12") is None
    assert get_visible_pause(
        [{"start_date": "2026-11-15", "end_date": "2026-11-17", "is_active": 1}],
        "2026-11-12"
    )["start_date"] == "2026-11-15"

    assert get_effective_days([0, 1, 2, 5], [1, 2, 3]) == [1, 2]
    assert get_effective_days([0, 1, 5], None) == [0, 1, 5]

    print("OK: pause_manager работает верно!")
