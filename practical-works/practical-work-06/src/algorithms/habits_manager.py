"""habits_manager: лимит привычек, формула, шаблоны и фильтрация."""

ALLOWED_TABS = ("all", "useful", "replacement")


def check_habit_limit(active_habits, max_limit=5):
    """Проверяет, достигнут ли лимит активных привычек."""
    current_count = 0
    for habit in active_habits:
        # Если ключа is_active нет, считаем привычку активной
        if habit.get("is_active", True):
            current_count += 1

    exceeded = current_count >= max_limit

    # Мягкое предупреждение без жёсткой блокировки
    warning = None
    if exceeded:
        warning = (
            f"У вас уже {current_count} активных привычек. "
            f"Новичкам легче удерживать не больше {max_limit}. "
            "Добавить ещё одну можно, но лучше сначала закрепить текущие."
        )

    return {
        "exceeded": exceeded,
        "current_count": current_count,
        "max_limit": max_limit,
        "warning": warning,
    }


def build_trigger_formula(trigger, action):
    """Собирает строку 'После {trigger} я {action}.'"""
    # None считаем пустым полем
    if trigger is None or action is None:
        return ""

    clean_trigger = trigger.strip()
    # Убираем точки в конце, чтобы не получилась двойная точка
    clean_action = action.strip().rstrip(".").strip()

    if clean_trigger == "" or clean_action == "":
        return ""

    return f"После {clean_trigger} я {clean_action}."


def create_from_template(template_id, templates_list):
    """Возвращает данные для формы привычки по шаблону или None."""
    for template in templates_list:
        if template.get("id") == template_id:
            # Копируем поля, чтобы не менять исходный шаблон
            form_data = dict(template["fields"])
            if "days" in form_data:
                form_data["days"] = list(form_data["days"])

            # Поля по умолчанию
            form_data["id"] = None
            form_data["is_focus"] = False
            if "replacement_plan" not in form_data:
                form_data["replacement_plan"] = ""
            return form_data

    return None


def _get_habit_id(habit):
    """Ключ сортировки: id привычки (0, если id нет)."""
    habit_id = habit.get("id")
    if habit_id is None:
        return 0
    return habit_id


def filter_and_sort_habits(habits, tab="all"):
    """Считает счётчики, фильтрует по вкладке и сортирует привычки."""
    # Неизвестная вкладка заменяется на "all"
    selected_tab = tab
    if selected_tab not in ALLOWED_TABS:
        selected_tab = "all"

    counts = {"all": 0, "useful": 0, "replacement": 0}
    focus_habits = []
    other_habits = []

    for habit in habits:
        if not habit.get("is_active", True):
            continue

        habit_type = habit.get("type")
        counts["all"] += 1
        if habit_type == "useful":
            counts["useful"] += 1
        elif habit_type == "replacement":
            counts["replacement"] += 1

        # Подходит ли привычка под выбранную вкладку
        if selected_tab == "all" or habit_type == selected_tab:
            if habit.get("is_focus"):
                focus_habits.append(habit)
            else:
                other_habits.append(habit)

    # Сначала фокус, затем остальные по id
    focus_habits.sort(key=_get_habit_id)
    other_habits.sort(key=_get_habit_id)

    return {
        "habits": focus_habits + other_habits,
        "selected": selected_tab,
        "counts": counts,
    }


if __name__ == "__main__":
    sample_habits = [
        {"id": 3, "name": "Вода", "type": "useful", "is_focus": False, "is_active": True},
        {"id": 2, "name": "Чай вместо сладкого", "type": "replacement", "is_focus": True, "is_active": True},
        {"id": 1, "name": "Чтение", "type": "useful", "is_focus": False},
        {"id": 4, "name": "Архив", "type": "useful", "is_focus": False, "is_active": False},
    ]

    # Лимит: пустой список, 4, 5 и 6 привычек
    many_habits = []
    for number in range(1, 7):
        many_habits.append({"id": number, "is_active": True})
    assert check_habit_limit([])["exceeded"] is False
    assert check_habit_limit(many_habits[:4])["exceeded"] is False
    assert check_habit_limit(many_habits[:5])["exceeded"] is True
    assert check_habit_limit(many_habits)["warning"] is not None

    # Формула
    assert build_trigger_formula("  обеда ", "прочитаю 10 страниц.") == "После обеда я прочитаю 10 страниц."
    assert build_trigger_formula("", "прочитаю") == ""

    # Шаблоны
    sample_templates = [
        {"id": "reading", "title": "Читать понемногу",
         "fields": {"name": "Читать каждый день", "type": "useful", "days": [0, 1, 2, 3, 4]}},
    ]
    form = create_from_template("reading", sample_templates)
    assert form["id"] is None and form["is_focus"] is False
    assert form["days"] is not sample_templates[0]["fields"]["days"]
    assert create_from_template("unknown", sample_templates) is None

    # Фильтрация: неизвестная вкладка не падает, фокус первый
    result = filter_and_sort_habits(sample_habits, tab="strange")
    assert result["selected"] == "all"
    assert result["counts"] == {"all": 3, "useful": 2, "replacement": 1}
    assert result["habits"][0]["id"] == 2
    assert filter_and_sort_habits([])["habits"] == []

    print("OK: habits_manager прошёл проверку!")
