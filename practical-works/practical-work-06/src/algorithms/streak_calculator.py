# Модуль: streak_calculator.py
# Серии «Огонёк», общая серия и дни без срыва
# Требования: ФТ-3.2, ФТ-3.3, ФТ-4.1, ФТ-6.1
# Исполнитель: Ершова А.Ю. (СР6, проект «Бережно»)

from datetime import date
from datetime import timedelta


def _is_paused(d, pauses):
    """Находится ли дата d на активной паузе.

    Правило контракта: end_date — это дата ВОЗОБНОВЛЕНИЯ, она не входит
    в паузу. День d на паузе, если start_date <= d < end_date.
    is_active может прийти как True, так и 1 (из SQLite) — учитываем оба.
    """
    for p in pauses:
        if not p.get("is_active"):
            continue                      # False, 0 или None — пауза не действует
        start = date.fromisoformat(p["start_date"])
        end = date.fromisoformat(p["end_date"])
        if start <= d < end:              # строго: end не включён!
            return True
    return False


def calculate_habit_streak(habit, logs, pauses, today_date):
    """Считает серию «Огонёк» одной привычки.

    Проходим по календарю от точки старта (created_at или самая ранняя
    запись) до today_date. Рабочий день с done/minimum наращивает серию,
    рабочий день без отметки обнуляет её (кроме сегодняшнего).
    longest_streak — максимум серии за всю историю.
    """
    today = date.fromisoformat(today_date)
    habit_id = habit["id"]

    # Собираем даты выполнения и самую раннюю запись этой привычки
    done_dates = set()
    earliest_log = None
    for log in logs:
        if log.get("habit_id") != habit_id:
            continue
        d = date.fromisoformat(log["log_date"])
        if earliest_log is None or d < earliest_log:
            earliest_log = d
        if log.get("status") in ("done", "minimum"):
            done_dates.add(d)

    allowed_days = set(habit.get("days", []))

    # Точка старта: created_at, но если логи старше — самый ранний лог
    start = None
    created = habit.get("created_at")
    if created:
        start = date.fromisoformat(created)
    if earliest_log is not None and (start is None or earliest_log < start):
        start = earliest_log
    if start is None:
        start = today                     # нет ни created_at, ни логов
    if start > today:
        start = today

    current = 0
    longest = 0
    d = start
    while d <= today:
        scheduled = d.weekday() in allowed_days
        if scheduled and not _is_paused(d, pauses):
            if d in done_dates:
                current += 1
                if current > longest:
                    longest = current
            elif d == today:
                pass                      # сегодня ещё не отмечено — не рвём
            else:
                current = 0               # рабочий день без отметки — разрыв
        d += timedelta(days=1)

    return {"habit_id": habit_id, "current_streak": current, "longest_streak": longest}


def calculate_overall_streak(habits, logs, pauses, today_date):
    """Общая серия пользователя для плашки «Твоя серия».

    День успешен, если ХОТЯ БЫ ОДНА активная привычка получила done
    или minimum. Дни глобальной паузы и дни, когда ничего не запланировано,
    пропускаются и серию не рвут. Сегодня без отметок — тоже не рвём.
    """
    today = date.fromisoformat(today_date)

    active_habits = [h for h in habits if h.get("is_active", True)]
    active_ids = {h["id"] for h in active_habits}

    # По каким дням недели вообще есть хоть одна запланированная привычка
    scheduled_weekdays = set()
    for h in active_habits:
        scheduled_weekdays.update(h.get("days", []))

    # Дни, когда было выполнено хоть что-то из активных привычек
    success_dates = set()
    earliest_log = None
    for log in logs:
        d = date.fromisoformat(log["log_date"])
        if earliest_log is None or d < earliest_log:
            earliest_log = d
        if log.get("status") in ("done", "minimum") and log.get("habit_id") in active_ids:
            success_dates.add(d)

    # Точка старта: самая ранняя привычка или самый ранний лог
    start = None
    for h in active_habits:
        c = h.get("created_at")
        if c:
            d0 = date.fromisoformat(c)
            if start is None or d0 < start:
                start = d0
    if earliest_log is not None and (start is None or earliest_log < start):
        start = earliest_log
    if start is None:
        start = today
    if start > today:
        start = today

    current = 0
    longest = 0
    d = start
    while d <= today:
        if (not _is_paused(d, pauses)
                and d.weekday() in scheduled_weekdays):
            if d in success_dates:
                current += 1
                if current > longest:
                    longest = current
            elif d == today:
                pass
            else:
                current = 0
        d += timedelta(days=1)

    return {"current_streak": current, "longest_streak": longest}


def calculate_clean_days(habit_start_date, relapse_dates, today_date):
    """Дни без срыва для заменяющих привычек (type == "replacement").

    - clean_days: от последнего срыва (или от старта, если срывов нет)
      до today_date, минимум 0. Сегодняшний день, если срыва сегодня
      не было, считается чистым.
    - last_relapse: дата последнего срыва или None.
    - best_clean_streak: лучший чистый интервал за всю историю.
    """
    today = date.fromisoformat(today_date)
    start = date.fromisoformat(habit_start_date)

    # Срывы в будущем (позже сегодня) не учитываем
    relapses = sorted(
        date.fromisoformat(r) for r in relapse_dates
        if date.fromisoformat(r) <= today
    )

    last_relapse = relapses[-1].isoformat() if relapses else None
    clean_days = max(0, (today - (relapses[-1] if relapses else start)).days)

    # Лучший чистый интервал:
    # - от старта до первого срыва;
    # - между соседними срывами (минус сам день срыва);
    # - от последнего срыва до сегодня.
    if relapses:
        best = (relapses[0] - start).days
        for i in range(1, len(relapses)):
            gap = (relapses[i] - relapses[i - 1]).days - 1
            if gap > best:
                best = gap
        if clean_days > best:
            best = clean_days
    else:
        best = clean_days

    return {"clean_days": clean_days,
            "last_relapse": last_relapse,
            "best_clean_streak": best}


if __name__ == "__main__":
    # Эталонный пример из инструкции:
    # дни недели 0..4 (Пн-Пт); 7 и 8 ноября 2026 — Сб/Вс (не в days),
    # 9 ноября — пауза (start=09, end=10, т.е. пауза только 9-го),
    # today = 10-е, возобновление. Ожидаем серию 3.
    sample_habit = {
        "id": 1, "name": "Читать", "type": "useful", "days": [0, 1, 2, 3, 4],
        "is_focus": True, "is_active": True, "created_at": "2026-11-01",
    }
    sample_logs = [
        {"habit_id": 1, "log_date": "2026-11-05", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-06", "status": "minimum", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-10", "status": "done", "reason": None},
    ]
    sample_pauses = [{"start_date": "2026-11-09", "end_date": "2026-11-10", "is_active": True}]

    # Проверка 1: эталон из инструкции (минимум + выходные + пауза)
    res = calculate_habit_streak(sample_habit, sample_logs, sample_pauses, "2026-11-10")
    assert res["current_streak"] == 3, "Ожидали 3, получили %s" % res
    assert res["longest_streak"] == 3, res

    # Проверка 2: день возобновления (d == end_date) уже НЕ пауза
    pauses_long = [{"start_date": "2026-11-09", "end_date": "2026-11-11", "is_active": True}]
    logs2 = sample_logs + [{"habit_id": 1, "log_date": "2026-11-11", "status": "done", "reason": None}]
    res2 = calculate_habit_streak(sample_habit, logs2, pauses_long, "2026-11-11")
    assert res2["current_streak"] == 3, res2   # 5, 6 ноября + 11-е после паузы 09-10
    assert res2["longest_streak"] == 3, res2


    # Проверка 3: неотмеченное «сегодня» не сбрасывает серию
    res3 = calculate_habit_streak(sample_habit, sample_logs[:2], sample_pauses, "2026-11-10")
    assert res3["current_streak"] == 2, res3   # сегодня пусто — но серия жива

    # Проверка 4: пропуск в рабочий день рвёт серию, longest сохраняется
    logs4 = [
        {"habit_id": 1, "log_date": "2026-11-04", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-05", "status": "skipped", "reason": "time"},
        {"habit_id": 1, "log_date": "2026-11-06", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-10", "status": "done", "reason": None},
    ]
    res4 = calculate_habit_streak(sample_habit, logs4, sample_pauses, "2026-11-10")
    assert res4["current_streak"] == 2, res4   # 6-е и 10-е (5-й — разрыв)
    assert res4["longest_streak"] == 2, res4

    # Проверка 5: логи чужой привычки игнорируются
    logs5 = sample_logs + [
        {"habit_id": 2, "log_date": "2026-11-10", "status": "done", "reason": None},
    ]
    res5 = calculate_habit_streak(sample_habit, logs5, sample_pauses, "2026-11-10")
    assert res5["current_streak"] == 3, res5

    # Проверка 6: нет логов вообще — нули без ошибок
    empty = calculate_habit_streak(sample_habit, [], [], "2026-11-10")
    assert empty == {"habit_id": 1, "current_streak": 0, "longest_streak": 0}, empty

    # Проверка 7: общая серия пользователя (та же история, тот же ответ)
    overall = calculate_overall_streak([sample_habit], sample_logs, sample_pauses, "2026-11-10")
    assert overall == {"current_streak": 3, "longest_streak": 3}, overall

    # Проверка 8: день без запланированных привычек серию не рвёт
    overall2 = calculate_overall_streak([sample_habit],
                                        sample_logs[:2], [], "2026-11-09")
    # 9 ноября понедельник, но отметок нет -> «сегодня» не рвёт серию;
    # 7-8 ноября — выходные -> пропускаются; серия от 5-6 ноября = 2
    assert overall2 == {"current_streak": 2, "longest_streak": 2}, overall2

    # Проверка 9: clean_days с двумя срывами
    clean = calculate_clean_days("2026-11-01", ["2026-11-05", "2026-11-08"], "2026-11-10")
    assert clean == {"clean_days": 2, "last_relapse": "2026-11-08",
                     "best_clean_streak": 4}, clean
    # интервалы: 1->5 ноября = 4 дня; 5->8 = 2 дня; 8->10 = 2 дня; лучший 4

    # Проверка 10: срывов нет — last_relapse None, счёт от старта
    clean2 = calculate_clean_days("2026-11-01", [], "2026-11-10")
    assert clean2 == {"clean_days": 9, "last_relapse": None, "best_clean_streak": 9}, clean2

    # Проверка 11: срыв в будущем игнорируется
    clean3 = calculate_clean_days("2026-11-01", ["2026-12-01"], "2026-11-10")
    assert clean3["last_relapse"] is None and clean3["clean_days"] == 9, clean3

    print("OK: streak_calculator прошёл все проверки!")
