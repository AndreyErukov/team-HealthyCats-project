# Модуль: schedule_adapter.py
# Адаптер расписания: данные привычек -> структуры для фронта
# Требования: ФТ-2.2 (экран «Расписание»), стыковка с app.py
# Исполнитель: Ершова А.Ю. (СР6, проект «Бережно»)

WEEKDAY_NAMES = ["Понедельник", "Вторник", "Среда", "Четверг",
                 "Пятница", "Суббота", "Воскресенье"]
DAY_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def adapt_habit_for_frontend(habit):
    """Карточка привычки в удобном для шаблонов виде.

    Главное преобразование: список чисел days ([0, 2, 6]) превращается
    в список из семи True/False — шаблону проще рисовать колонки Пн..Вс.
    Заодно подставляем запасной текст минимума, если minimum_task пуст.
    """
    days = habit.get("days", [])
    minimum_task = habit.get("minimum_task")
    if not minimum_task and habit.get("minimum"):
        minimum_task = "Минимум: %s" % habit["minimum"]

    return {
        "id": habit["id"],
        "name": habit["name"],
        "type": habit.get("type", "useful"),
        "goal": habit.get("goal", ""),
        "minimum": habit.get("minimum", ""),
        "minimum_task": minimum_task or "",
        "duration": habit.get("duration", ""),
        "days": [wd in days for wd in range(7)],
        "days_short": [DAY_SHORT[wd] for wd in sorted(days) if 0 <= wd < 7],
        "is_active": habit.get("is_active", True),
    }


def build_week_schedule(habits):
    """Расписание недели, сгруппированное по дням.

    Возвращает список дней, где есть хотя бы одна активная привычка:
    [{"weekday": 0, "day_name": "Понедельник", "habits": [...]}, ...]
    Дни отсортированы Пн->Вс, привычки внутри дня — по алфавиту.
    Неактивные привычки не попадают в расписание вовсе.
    """
    by_day = {}
    for h in habits:
        if not h.get("is_active", True):
            continue
        card = adapt_habit_for_frontend(h)
        for wd in h.get("days", []):
            if 0 <= wd < 7:
                by_day.setdefault(wd, []).append(dict(card))

    result = []
    for wd in sorted(by_day):
        by_day[wd].sort(key=lambda c: c["name"])
        result.append({"weekday": wd,
                       "day_name": WEEKDAY_NAMES[wd],
                       "habits": by_day[wd]})
    return result


def format_schedule_summary(habits):
    """Короткая строка-сводка для шапки экрана «Расписание».

    Пример: «Активных привычек: 3 (Пн — 2, Ср — 1, Сб — 2)».
    Пусто -> «Пока нет активных привычек».
    """
    active = [h for h in habits if h.get("is_active", True)]
    if not active:
        return "Пока нет активных привычек"

    counts = {}
    for h in active:
        for wd in h.get("days", []):
            if 0 <= wd < 7:
                counts[wd] = counts.get(wd, 0) + 1

    parts = ["%s — %d" % (DAY_SHORT[wd], counts[wd]) for wd in sorted(counts)]
    n = len(active)
    word = "привычка" if n == 1 else ("привычки" if 2 <= n <= 4 else "привычек")
    return "Активных привычек: %d (%s)" % (n, ", ".join(parts))


if __name__ == "__main__":
    h1 = {"id": 1, "name": "Читать", "type": "useful", "goal": "10 страниц",
          "minimum": "1 страница", "duration": "10 минут",
          "days": [0, 2, 6], "is_active": True, "created_at": "2026-11-01"}
    h2 = {"id": 2, "name": "Зарядка", "type": "useful", "goal": "15 минут",
          "minimum": "5 минут", "minimum_task": "Потянуться 5 минут",
          "duration": "15 минут", "days": [0, 2], "is_active": True}
    h3 = {"id": 3, "name": "Архив", "type": "useful", "days": [0],
          "is_active": False}  # неактивная — в расписание не попадает

    # Проверка 1: адаптация карточки — дни как булевы, короткие названия
    card = adapt_habit_for_frontend(h1)
    assert card["days"] == [True, False, True, False, False, False, True], card
    assert card["days_short"] == ["Пн", "Ср", "Вс"], card

    # Уточнение проверки 1: у h1 есть minimum, значит подставится запасной текст
    assert card["minimum_task"] == "Минимум: 1 страница", card
    # А у h2 minimum_task задан — он и вернётся как есть
    card2 = adapt_habit_for_frontend(h2)
    assert card2["minimum_task"] == "Потянуться 5 минут", card2


    # Проверка 2: группировка по дням, сортировка, неактивные исключены
    sched = build_week_schedule([h1, h2, h3])
    assert [d["weekday"] for d in sched] == [0, 2, 6], sched
    assert sched[0]["day_name"] == "Понедельник", sched
    names_monday = [c["name"] for c in sched[0]["habits"]]
    assert names_monday == ["Зарядка", "Читать"], names_monday  # алфавит
    # среда (индекс 1 в списке): обе привычки по алфавиту
    assert sched[1]["weekday"] == 2, sched[1]
    assert [c["name"] for c in sched[1]["habits"]] == ["Зарядка", "Читать"], sched[1]
    # воскресенье (индекс 2 в списке): только «Читать»
    assert sched[2]["weekday"] == 6, sched[2]
    assert sched[2]["habits"][0]["name"] == "Читать", sched[2]

    # архивная привычка нигде не встречается
    assert all("Архив" not in [c["name"] for c in d["habits"]] for d in sched)

    # Проверка 3: копии карточек независимы между днями
    sched2 = build_week_schedule([h1, h2])
    sched2[0]["habits"][0]["name"] = "ИЗМЕНЕНО"
    assert sched2[2]["habits"][0]["name"] != "ИЗМЕНЕНО", sched2

    # Проверка 4: пустой список — пустое расписание и запасная строка
    assert build_week_schedule([]) == [], build_week_schedule([])
    assert format_schedule_summary([]) == "Пока нет активных привычек"

    # Проверка 5: сводка — единственное и множественное число
    assert format_schedule_summary([h1]) == "Активных привычек: 1 (Пн — 1, Ср — 1, Вс — 1)"
    summary = format_schedule_summary([h1, h2, h3])
    assert summary == "Активных привычек: 2 (Пн — 2, Ср — 2, Вс — 1)", summary

    print("OK: schedule_adapter прошёл все проверки!")
