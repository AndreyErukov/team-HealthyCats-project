# Модуль: miss_support.py
# Поддержка после пропуска и «Совет дня»
# Требования: ФТ-5.1, ФТ-5.2, ФТ-5.3, ФТ-5.5 (экраны «Поддержка» и «Сегодня»)
# Исполнитель: Ершова А.Ю. (СР6, проект «Бережно»)

from datetime import date

# Словарь допустимых причин пропуска — коды приходят с radio-кнопок
# экрана support.html, а надписи показываются пользователю.
# ВАЖНО: имена ключей согласованы с ТЗ, не переименовывать!
REASON_LABELS = {
    "time": "Не хватило времени",
    "forgot": "Забыл(а)",
    "energy": "Не было сил",
    "plans": "Изменились планы",
    "hard": "Слишком сложно",
    "other": "Другая причина",
}


def get_soft_next_step(habit):
    """Формирует данные для правой карточки «Мягкий следующий шаг»
    на экране поддержки.

    Логика: если у привычки есть готовая формулировка минимума
    (minimum_task) — берём её. Если нет — собираем из поля minimum
    строку вида «Минимум: 1 страница». Плюс добавляем поддерживающую
    фразу — одну и ту же для всех, её можно потом оживить через ИИ.
    """
    minimum_task = habit.get("minimum_task")
    if not minimum_task:
        minimum_task = "Минимум: %s" % habit.get("minimum", "")

    return {
        "habit_id": habit["id"],
        "minimum_task": minimum_task,
        "time_hint": habit.get("duration", ""),
        "support_message": "Пропуск — это не провал. Начните с малого: "
                           "минимум тоже продлевает вашу серию.",
    }


def record_miss_reason(habit_id, log_date, reason):
    """Проверяет данные от формы пропуска и готовит запись для базы.

    Проверяем две вещи:
    1) reason — это один из кодов из REASON_LABELS (иначе что-то сломалось);
    2) log_date — корректная ISO-дата «YYYY-MM-DD».

    Если всё верно — возвращаем готовый словарь log_entry со статусом
    "skipped", его Евгений сразу сохранит в БД. Если нет — is_valid=False
    и понятный текст ошибки. Функция ничего не печатает и ничего не
    сохраняет сама: только проверка и возврат.
    """
    if reason not in REASON_LABELS:
        return {"is_valid": False, "log_entry": None,
                "error": "Неизвестная причина пропуска: %r" % (reason,)}

    try:
        date.fromisoformat(log_date)
    except (TypeError, ValueError):
        return {"is_valid": False, "log_entry": None,
                "error": "Некорректная дата: %r (нужен формат YYYY-MM-DD)" % (log_date,)}

    log_entry = {
        "habit_id": habit_id,
        "log_date": log_date,
        "status": "skipped",
        "reason": reason,
    }
    return {"is_valid": True, "log_entry": log_entry, "error": None}


def prepare_ai_miss_context(habit, recent_logs):
    """Собирает статистику пропусков одной привычки за последние 14 дней
    для модуля ИИ-поддержки Евгения (ai_client.py).

    Логика: проходим по логам (они уже отфильтрованы за 14 дней),
    считаем done / minimum / пропуски (skipped + relapse),
    а причины складываем в счётчик. Потом сортируем причины
    по убыванию частоты — чтобы ИИ видел главную проблему первым пунктом.
    """
    done_count = 0
    minimum_count = 0
    miss_count = 0
    reason_counts = {}

    for log in recent_logs:
        status = log.get("status")
        if status == "done":
            done_count += 1
        elif status == "minimum":
            minimum_count += 1
        elif status in ("skipped", "relapse"):
            miss_count += 1
            reason = log.get("reason") or "other"
            reason_counts[reason] = reason_counts.get(reason, 0) + 1

    # Переводим коды причин в русские названия и сортируем по убыванию.
    top_reasons = [
        {"reason": REASON_LABELS.get(code, code), "count": count}
        for code, count in sorted(reason_counts.items(),
                                  key=lambda item: (-item[1], item[0]))
    ]

    return {
        "habit_name": habit.get("name", ""),
        "goal": habit.get("goal", ""),
        "minimum": habit.get("minimum", ""),
        "days": habit.get("days", []),
        "done_count": done_count,
        "minimum_count": minimum_count,
        "miss_count": miss_count,
        "top_reasons": top_reasons,
    }


def get_daily_tip(tips_list, today_date):
    """Выбирает один «Совет дня» из списка советов.

    Требование ТЗ: совет должен быть детерминированным — сегодня на
    главной странице всегда один и тот же совет, а завтра он сменится.
    Для этого используем номер дня (toordinal) с остатком от деления
    на длину списка: формула простая и повторяемая.

    Если список пуст — возвращаем запасной совет, чтобы экран
    «Сегодня» не сломался.
    """
    if not tips_list:
        return {"id": 0, "title": "Совет дня",
                "text": "Упростить шаг — это тоже прогресс."}

    index = date.fromisoformat(today_date).toordinal() % len(tips_list)
    return tips_list[index]


if __name__ == "__main__":
    demo_habit = {
        "id": 1, "name": "Читать", "type": "useful",
        "goal": "10 страниц", "minimum": "1 страница",
        "minimum_task": "Прочитать 1 страницу", "duration": "10 минут",
        "days": [0, 1, 2, 3, 4], "is_active": True,
    }

    # Проверка 1: мягкий следующий шаг использует готовый minimum_task
    step = get_soft_next_step(demo_habit)
    assert step["minimum_task"] == "Прочитать 1 страницу", step

    # Проверка 2: если minimum_task нет — собираем из minimum
    habit_no_task = dict(demo_habit, minimum_task=None)
    step2 = get_soft_next_step(habit_no_task)
    assert step2["minimum_task"] == "Минимум: 1 страница", step2

    # Проверка 3: корректный пропуск -> готовая запись со статусом skipped
    res = record_miss_reason(1, "2026-11-09", "energy")
    assert res["is_valid"] is True and res["error"] is None
    assert res["log_entry"] == {"habit_id": 1, "log_date": "2026-11-09",
                                "status": "skipped", "reason": "energy"}

    # Проверка 4: неизвестная причина и кривая дата дают is_valid=False
    assert record_miss_reason(1, "2026-11-09", "лень")["is_valid"] is False
    assert record_miss_reason(1, "09.11.2026", "time")["is_valid"] is False

    # Проверка 5: статистика пропусков и сортировка по убыванию
    logs = [
        {"habit_id": 1, "log_date": "2026-11-05", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-06", "status": "minimum", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-07", "status": "skipped", "reason": "time"},
        {"habit_id": 1, "log_date": "2026-11-08", "status": "skipped", "reason": "time"},
        {"habit_id": 1, "log_date": "2026-11-09", "status": "skipped", "reason": "energy"},
    ]
    ctx = prepare_ai_miss_context(demo_habit, logs)
    assert ctx["done_count"] == 1 and ctx["minimum_count"] == 1 and ctx["miss_count"] == 3
    assert ctx["top_reasons"][0]["reason"] == "Не хватило времени"
    assert ctx["top_reasons"][0]["count"] == 2

    # Проверка 6: совет дня детерминирован и меняется на следующий день
    tips = [{"id": 1, "title": "Начни с малого", "text": "Упростить шаг — это тоже прогресс."},
            {"id": 2, "title": "Не рви серию", "text": "Минимум продлевает «Огонёк»."}]
    assert get_daily_tip(tips, "2026-11-09") == get_daily_tip(tips, "2026-11-09")
    assert get_daily_tip(tips, "2026-11-09")["id"] != get_daily_tip(tips, "2026-11-10")["id"]

    # Проверка 7: пустой список советов не ломает страницу
    fallback = get_daily_tip([], "2026-11-09")
    assert fallback["id"] == 0 and "прогресс" in fallback["text"]

    print("OK: miss_support прошёл все проверки!")
