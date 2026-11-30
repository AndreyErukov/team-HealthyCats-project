"""miss_support: поддержка после пропуска и совет дня."""

from datetime import date

REASON_LABELS = {
    "time": "Не хватило времени",
    "forgot": "Забыл(а)",
    "energy": "Не было сил",
    "plans": "Изменились планы",
    "hard": "Слишком сложно",
    "other": "Другая причина",
}

MISS_STATUSES = ("skipped", "relapse")

# Запасной совет на случай пустого списка
DEFAULT_TIP = {
    "id": 0,
    "title": "Маленький шаг — тоже шаг",
    "text": "Сделай сегодня самую простую версию привычки.",
}


def get_soft_next_step(habit):
    """Готовит данные для карточки 'Мягкий следующий шаг'."""
    minimum_task = habit.get("minimum_task")
    if not minimum_task:
        if habit.get("minimum"):
            minimum_task = f"Минимум: {habit['minimum']}"
        else:
            minimum_task = "Сделай самый маленький шаг"

    time_hint = habit.get("duration")
    if not time_hint:
        time_hint = "Пара минут"

    return {
        "habit_id": habit.get("id"),
        "minimum_task": minimum_task,
        "time_hint": time_hint,
        "support_message": "Пропуск — это не провал. Маленький шаг сегодня уже считается.",
    }


def record_miss_reason(habit_id, log_date, reason):
    """Проверяет причину и дату, готовит запись лога со статусом skipped."""
    if reason not in REASON_LABELS:
        return {"is_valid": False, "log_entry": None, "error": "Неизвестная причина пропуска."}

    # Проверяем, что дата в формате YYYY-MM-DD
    try:
        date.fromisoformat(log_date)
    except (ValueError, TypeError):
        return {"is_valid": False, "log_entry": None, "error": "Некорректная дата, нужен формат ГГГГ-ММ-ДД."}

    log_entry = {
        "habit_id": habit_id,
        "log_date": log_date,
        "status": "skipped",
        "reason": reason,
    }
    return {"is_valid": True, "log_entry": log_entry, "error": None}


def _get_reason_count(reason_item):
    """Ключ сортировки: сколько раз встретилась причина."""
    return reason_item["count"]


def prepare_ai_miss_context(habit, recent_logs):
    """Собирает сводку по логам привычки для ai_client.py."""
    done_count = 0
    minimum_count = 0
    miss_count = 0
    reason_counts = {}

    for log in recent_logs:
        if log.get("habit_id") != habit.get("id"):
            continue

        status = log.get("status")
        if status == "done":
            done_count += 1
        elif status == "minimum":
            minimum_count += 1
        elif status in MISS_STATUSES:
            miss_count += 1
            reason = log.get("reason")
            if reason is None:
                continue
            # Незнакомый код считаем как "other"
            if reason not in REASON_LABELS:
                reason = "other"
            reason_counts[reason] = reason_counts.get(reason, 0) + 1

    # Переводим коды в русские названия и сортируем по убыванию
    top_reasons = []
    for reason_code in reason_counts:
        top_reasons.append({
            "reason": REASON_LABELS[reason_code],
            "count": reason_counts[reason_code],
        })
    top_reasons.sort(key=_get_reason_count, reverse=True)

    return {
        "habit_name": habit.get("name", ""),
        "goal": habit.get("goal", ""),
        "minimum": habit.get("minimum", ""),
        "days": list(habit.get("days", [])),
        "done_count": done_count,
        "minimum_count": minimum_count,
        "miss_count": miss_count,
        "top_reasons": top_reasons,
    }


def get_daily_tip(tips_list, today_date):
    """Выбирает совет дня: один и тот же в течение дня, новый на следующий."""
    if not tips_list:
        return dict(DEFAULT_TIP)

    index = date.fromisoformat(today_date).toordinal() % len(tips_list)
    tip = tips_list[index]
    return {"id": tip["id"], "title": tip["title"], "text": tip["text"]}


if __name__ == "__main__":
    sample_habit = {
        "id": 1, "name": "Читать каждый день", "goal": "10 страниц", "minimum": "1 страница",
        "minimum_task": "Прочитать 1 стр", "duration": "10 минут", "days": [0, 1, 2, 3, 4],
    }

    # Мягкий шаг
    step = get_soft_next_step(sample_habit)
    assert step["habit_id"] == 1 and step["minimum_task"] == "Прочитать 1 стр"
    assert get_soft_next_step({"id": 2, "minimum": "1 стакан"})["minimum_task"] == "Минимум: 1 стакан"

    # Причина пропуска
    good = record_miss_reason(1, "2026-11-09", "energy")
    assert good["is_valid"] is True and good["log_entry"]["status"] == "skipped"
    assert record_miss_reason(1, "2026-11-09", "lazy")["is_valid"] is False
    assert record_miss_reason(1, "09.11.2026", "time")["is_valid"] is False

    # Контекст: top_reasons отсортированы по убыванию
    sample_logs = [
        {"habit_id": 1, "log_date": "2026-11-02", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-03", "status": "skipped", "reason": "energy"},
        {"habit_id": 1, "log_date": "2026-11-04", "status": "skipped", "reason": "time"},
        {"habit_id": 1, "log_date": "2026-11-05", "status": "skipped", "reason": "time"},
        {"habit_id": 1, "log_date": "2026-11-06", "status": "minimum", "reason": None},
    ]
    context = prepare_ai_miss_context(sample_habit, sample_logs)
    assert context["done_count"] == 1 and context["minimum_count"] == 1
    assert context["miss_count"] == 3
    assert context["top_reasons"][0] == {"reason": "Не хватило времени", "count": 2}

    # Совет дня: пустой список и стабильность в течение дня
    sample_tips = [
        {"id": 1, "title": "Начни с малого", "text": "Упростить шаг — это тоже прогресс."},
        {"id": 2, "title": "Привяжи к делу", "text": "Привычка легче держится за готовый ритуал."},
    ]
    assert get_daily_tip([], "2026-11-09") == DEFAULT_TIP
    assert get_daily_tip(sample_tips, "2026-11-09") == get_daily_tip(sample_tips, "2026-11-09")
    assert get_daily_tip(sample_tips, "2026-11-09") != get_daily_tip(sample_tips, "2026-11-10")

    print("OK: miss_support прошёл проверку!")