# Модуль: statistics_heatmap.py
# Тепловая карта за месяц, график «Волна» и недельная сводка
# Требования: ФТ-7.1, ФТ-7.2, ФТ-7.3 (экран «Прогресс»)
# Исполнитель: Ершова А.Ю. (СР6, проект «Бережно»)

import calendar
from datetime import date, timedelta

SUCCESS_STATUSES = ("done", "minimum")
ALL_STATUSES = ("done", "minimum", "skipped", "relapse")


def _level(percent):
    """Интенсивность клетки: 0 — пусто, 4 — всё выполнено."""
    if percent <= 0:
        return 0
    if percent <= 33:
        return 1
    if percent <= 66:
        return 2
    if percent < 100:
        return 3
    return 4


def build_month_heatmap(habits, logs, year, month):
    """Клеточки календаря за месяц.

    Для каждого дня считаем: сколько активных привычек запланировано
    (по их расписанию days) и сколько из них отмечено done/minimum.
    level — интенсивность цвета клетки для фронта:
    None — день без задач (серый), 0 — ничего не сделано,
    1..3 — частично, 4 — всё выполнено.
    Карта — это честная картина отметок, серия и паузы тут не участвуют.
    """
    success_by_day = {}
    for log in logs:
        if log.get("status") in SUCCESS_STATUSES:
            success_by_day.setdefault(log["log_date"], set()).add(log.get("habit_id"))

    days_in_month = calendar.monthrange(year, month)[1]
    cells = []
    for day_num in range(1, days_in_month + 1):
        d = date(year, month, day_num)
        key = d.isoformat()
        scheduled_ids = {
            h["id"] for h in habits
            if h.get("is_active", True) and d.weekday() in h.get("days", [])
        }
        completed_ids = success_by_day.get(key, set()) & scheduled_ids
        n_sched = len(scheduled_ids)
        n_done = len(completed_ids)
        if n_sched == 0:
            percent = None
            level = None
        else:
            percent = round(100 * n_done / n_sched)
            level = _level(percent)
        cells.append({"date": key, "scheduled": n_sched,
                      "completed": n_done, "percent": percent, "level": level})
    return cells


def build_wave_data(logs, start_date, end_date):
    """Данные для графика «Волна»: статусы по каждому дню периода.

    На вход приходит уже отфильтрованный список логов (отбор по
    пользователю делает Андрей в app.py). Дни без логов тоже попадают
    в результат — с нулями, чтобы график не «сжимался».
    """
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)

    counts = {}
    for log in logs:
        d = log.get("log_date")
        if not (start <= date.fromisoformat(d) <= end):
            continue
        status = log.get("status")
        if status not in ALL_STATUSES:
            continue
        counts.setdefault(d, {"done": 0, "minimum": 0, "skipped": 0, "relapse": 0})
        counts[d][status] += 1

    wave = []
    d = start
    while d <= end:
        key = d.isoformat()
        wave.append({"date": key,
                     **counts.get(key, {"done": 0, "minimum": 0, "skipped": 0, "relapse": 0})})
        d += timedelta(days=1)
    return wave


def calculate_week_summary(habits, logs, today_date, days=7):
    """Недельная сводка за последние `days` дней (включая сегодня).

    success_days — дни, когда хоть одна привычка сделана полностью;
    minimum_days — дни, когда был только минимум (в процент идёт наравне
    с done — философия «Бережно»); missed_days — запланированные дни без
    отметки, кроме сегодняшнего: день ещё не закончился.
    """
    today = date.fromisoformat(today_date)
    start = today - timedelta(days=days - 1)

    logs_by_day = {}
    for log in logs:
        logs_by_day.setdefault(log.get("log_date"), []).append(log)

    success_days = 0
    minimum_days = 0
    missed_days = 0
    d = start
    while d <= today:
        key = d.isoformat()
        scheduled_ids = {
            h["id"] for h in habits
            if h.get("is_active", True) and d.weekday() in h.get("days", [])
        }
        if scheduled_ids:
            statuses = set()
            for log in logs_by_day.get(key, []):
                if log.get("habit_id") in scheduled_ids:
                    statuses.add(log.get("status"))
            if "done" in statuses:
                success_days += 1
            elif "minimum" in statuses:
                minimum_days += 1
            elif key != today_date:
                missed_days += 1
        d += timedelta(days=1)

    days_counted = success_days + minimum_days + missed_days
    percent = round(100 * (success_days + minimum_days) / days_counted) if days_counted else 0
    return {"success_days": success_days, "minimum_days": minimum_days,
            "missed_days": missed_days, "days_counted": days_counted,
            "percent": percent}


if __name__ == "__main__":
    # Календарь ноября 2026: 1-е — воскресенье, 2-6 — Пн-Пт,
    # 7-8 — выходные, 30 дней в месяце.
    h1 = {"id": 1, "name": "Читать", "type": "useful",
          "days": [0, 1, 2, 3, 4], "is_active": True, "created_at": "2026-11-01"}
    logs = [
        {"habit_id": 1, "log_date": "2026-11-02", "status": "skipped", "reason": "time"},
        {"habit_id": 1, "log_date": "2026-11-03", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-04", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-05", "status": "done", "reason": None},
        {"habit_id": 1, "log_date": "2026-11-06", "status": "minimum", "reason": None},
    ]

    # Проверка 1: тепловая карта ноября
    cells = build_month_heatmap([h1], logs, 2026, 11)
    assert len(cells) == 30, len(cells)
    # 1 ноября — воскресенье, задач нет: серая клетка
    assert cells[0] == {"date": "2026-11-01", "scheduled": 0, "completed": 0,
                        "percent": None, "level": None}, cells[0]
    # 2 ноября — запланировано, но пропуск: пустая клетка
    assert cells[1]["percent"] == 0 and cells[1]["level"] == 0, cells[1]
    # 3-6 ноября — всё выполнено: самые яркие клетки
    assert all(cells[i]["level"] == 4 and cells[i]["percent"] == 100
               for i in (2, 3, 4, 5)), [cells[i] for i in (2, 3, 4, 5)]
    # 7 ноября — суббота, не запланирована
    assert cells[6]["scheduled"] == 0, cells[6]
    assert cells[29]["date"] == "2026-11-30", cells[29]

    # Проверка 2: вторая привычка делает клетку частично закрашенной
    h2 = {"id": 2, "name": "Зарядка", "type": "useful",
          "days": [0], "is_active": True, "created_at": "2026-11-01"}
    logs2 = logs + [{"habit_id": 2, "log_date": "2026-11-02", "status": "done", "reason": None}]
    cells2 = build_month_heatmap([h1, h2], logs2, 2026, 11)
    assert cells2[1]["scheduled"] == 2 and cells2[1]["completed"] == 1, cells2[1]
    assert cells2[1]["percent"] == 50 and cells2[1]["level"] == 2, cells2[1]

    # Проверка 3: «Волна» — статусы по дням, включая пустые дни
    wave = build_wave_data(logs2, "2026-11-02", "2026-11-04")
    assert wave == [
        {"date": "2026-11-02", "done": 1, "minimum": 0, "skipped": 1, "relapse": 0},
        {"date": "2026-11-03", "done": 1, "minimum": 0, "skipped": 0, "relapse": 0},
        {"date": "2026-11-04", "done": 1, "minimum": 0, "skipped": 0, "relapse": 0},
    ], wave
    wave2 = build_wave_data(logs2, "2026-11-07", "2026-11-08")
    assert wave2 == [
        {"date": "2026-11-07", "done": 0, "minimum": 0, "skipped": 0, "relapse": 0},
        {"date": "2026-11-08", "done": 0, "minimum": 0, "skipped": 0, "relapse": 0},
    ], wave2

    # Проверка 4: недельная сводка (today = 6 ноября)
    # Окно 31.10-06.11: запланированы 2,3,4,5,6; 2 — пропуск, 3-5 done,
    # 6 — minimum. percent = (3 + 1) / 5 = 80
    week = calculate_week_summary([h1], logs, "2026-11-06")
    assert week == {"success_days": 3, "minimum_days": 1, "missed_days": 1,
                    "days_counted": 5, "percent": 80}, week

    # Проверка 5: сегодня без отметки не считается пропуском
    # Окно 5-11: 5 done, 6 minimum, 9 и 10 — пропуски, 11 — сегодня.
    week2 = calculate_week_summary([h1], logs, "2026-11-11")
    assert week2 == {"success_days": 1, "minimum_days": 1, "missed_days": 2,
                     "days_counted": 4, "percent": 50}, week2

    # Проверка 6: расписание пустое — нули без деления на ноль
    h3 = {"id": 3, "name": "Пусто", "type": "useful", "days": [], "is_active": True}
    week3 = calculate_week_summary([h3], [], "2026-11-06")
    assert week3["days_counted"] == 0 and week3["percent"] == 0, week3

    print("OK: statistics_heatmap прошёл все проверки!")
