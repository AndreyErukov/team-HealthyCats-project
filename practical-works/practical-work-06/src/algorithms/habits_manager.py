"""Модуль 1. algorithms/habits_manager.py — Шаблоны, формула, лимит и фильтрация.

Требования ТЗ: ФТ-1.1, ФТ-1.2, ФТ-1.3, ФТ-1.4, ФТ-3.1, ФТ-4.2.
Экраны: «Мои привычки» и «Создание привычки».

Структура привычки (dict):
    {
        "id": int, "name": str,
        "trigger": str, "action": str, "formula": str,
        "category": "useful" | "replacement",
        "is_focus": bool, "is_active": bool,
        "replacement_plan": str, "template_id": str,
    }
"""

from __future__ import annotations

import copy

# ---------------------------------------------------------------------------
# ФТ-1.1 — Лимит активных привычек (жёсткая блокировка при превышении)
# ---------------------------------------------------------------------------

MAX_ACTIVE_HABITS = 5


def check_habit_limit(active_habits: list[dict], max_limit: int = 5) -> dict:
    """Проверяет, не превышен ли лимит активных привычек.

    Считает количество активных привычек (is_active == True, если ключ
    есть; если ключа нет — привычка считается активной). Проверяет,
    достигнут ли лимит (count >= max_limit). Если лимит достигнут —
    формирует предупреждение о жёсткой блокировке.

    Args:
        active_habits: список привычек (dict).
        max_limit: максимальное число активных привычек (по умолчанию 5).

    Returns:
        dict: {"exceeded": bool, "current_count": int,
               "max_limit": int, "warning": str | None}
    """
    current_count = sum(1 for h in active_habits if h.get("is_active", True))
    exceeded = current_count >= max_limit
    warning = None
    if exceeded:
        warning = (
            f"Лимит активных привычек ({max_limit}) достигнут: "
            f"сейчас активно {current_count}. "
            "Создание новой привычки заблокировано — "
            "завершите или отключите одну из текущих."
        )
    return {
        "exceeded": exceeded,
        "current_count": current_count,
        "max_limit": max_limit,
        "warning": warning,
    }


# ---------------------------------------------------------------------------
# ФТ-1.2 — Формула привычки «После [триггер] я [действие]»
# ---------------------------------------------------------------------------

def build_trigger_formula(trigger: str, action: str) -> str:
    """Собирает строку формулы привычки по шаблону «После [trigger] я [action]».

    Без завершающей точки. Если trigger или action пустые (или только
    пробелы) — возвращает пустую строку.

    Args:
        trigger: триггер (например, «пробуждения»).
        action: действие (например, «выпью стакан воды»).

    Returns:
        str: формула или пустая строка "".
    """
    trigger = (trigger or "").strip()
    action = (action or "").strip()
    if not trigger or not action:
        return ""
    return f"После {trigger} я {action}"


# ---------------------------------------------------------------------------
# ФТ-1.3 — Шаблон формы для экрана «Создание привычки»
# ---------------------------------------------------------------------------

def create_form_template(template_id: str, templates_list: list[dict]) -> dict | None:
    """Ищет шаблон с template_id в templates_list.

    Если найден — возвращает копию словаря шаблона с добавленным полем
    "template_fields" (поля для заполнения habit_form.html) и значениями
    по умолчанию {id: None, is_focus: False, replacement_plan: ""}.
    Если не найден — возвращает None.

    Args:
        template_id: идентификатор шаблона.
        templates_list: список шаблонов (dict с ключами id, name, fields).

    Returns:
        dict | None: копия шаблона с полем "template_fields" или None.
    """
    for template in templates_list:
        if template.get("id") == template_id:
            result = copy.deepcopy(template)
            fields = template.get("fields") or {}
            result["template_fields"] = {
                "id": None,
                "is_focus": False,
                "replacement_plan": "",
                **copy.deepcopy(fields),
            }
            return result
    return None


# ---------------------------------------------------------------------------
# ФТ-1.4 — Фильтрация и сортировка для экрана «Мои привычки»
# ---------------------------------------------------------------------------

VALID_TABS = ("all", "useful", "replacement")


def filter_and_sort_habits(habits: list[dict], tab: str = "all") -> dict:
    """Фильтрует и сортирует привычки по выбранной вкладке.

    1) Считает счётчики по всем активным привычкам:
       all, useful, replacement.
    2) Если tab не входит в ("all", "useful", "replacement") — сбрасывает
       на "all".
    3) Отбирает подходящие привычки и сортирует: сначала привычки с
       is_focus == True, затем по имени.

    Args:
        habits: список привычек (dict).
        tab: вкладка — "all", "useful" или "replacement".

    Returns:
        dict: {"habits": list[dict], "selected": str,
               "counts": {"all": int, "useful": int, "replacement": int}}
    """
    active = [h for h in habits if h.get("is_active", True)]
    counts = {
        "all": len(active),
        "useful": sum(1 for h in active if h.get("category") == "useful"),
        "replacement": sum(1 for h in active if h.get("category") == "replacement"),
    }
    selected = tab if tab in VALID_TABS else "all"
    if selected == "all":
        filtered = list(active)
    else:
        filtered = [h for h in active if h.get("category") == selected]
    filtered.sort(key=lambda h: (not h.get("is_focus", False), h.get("name", "").lower()))
    return {"habits": filtered, "selected": selected, "counts": counts}


# ---------------------------------------------------------------------------
# Демо-данные и самопроверка
# ---------------------------------------------------------------------------

DEMO_TEMPLATES: list[dict] = [
    {"id": "morning", "name": "Утренняя привычка",
     "fields": {"trigger": "пробуждения", "action": "выпью стакан воды"}},
    {"id": "reading", "name": "Чтение",
     "fields": {"trigger": "завтрака", "action": "прочитаю 10 минут"}},
    {"id": "health", "name": "Здоровье",
     "fields": {"trigger": "обеда", "action": "пройдусь пешком 15 минут"}},
]

DEMO_HABITS: list[dict] = [
    {"id": 1, "name": "Утренняя зарядка", "trigger": "пробуждения",
     "action": "сделаю 5-минутную зарядку", "category": "useful",
     "is_focus": True, "is_active": True, "replacement_plan": "", "template_id": "morning"},
    {"id": 2, "name": "Чтение 10 минут", "trigger": "завтрака",
     "action": "прочитаю 10 минут", "category": "useful",
     "is_focus": False, "is_active": True, "replacement_plan": "", "template_id": "reading"},
    {"id": 3, "name": "Без сладкого после 18:00", "trigger": "ужина",
     "action": "не буду есть сладкое", "category": "replacement",
     "is_focus": False, "is_active": True,
     "replacement_plan": "Вместо сладкого — чай с мёдом", "template_id": ""},
    {"id": 4, "name": "Медитация", "trigger": "обеда",
     "action": "помедитирую 5 минут", "category": "useful",
     "is_focus": False, "is_active": False, "replacement_plan": "", "template_id": ""},
]


if __name__ == "__main__":
    # ФТ-1.1: лимит
    print(check_habit_limit(DEMO_HABITS))
    assert check_habit_limit(DEMO_HABITS)["current_count"] == 3
    assert check_habit_limit(DEMO_HABITS, max_limit=3)["exceeded"] is True
    assert check_habit_limit(DEMO_HABITS, max_limit=3)["warning"] is not None

    # ФТ-1.2: формула
    assert build_trigger_formula("пробуждения", "выпью стакан воды") == \
        "После пробуждения я выпью стакан воды"
    assert build_trigger_formula("", "действие") == ""
    assert build_trigger_formula("триггер", "  ") == ""

    # ФТ-1.3: шаблон формы
    tpl = create_form_template("morning", DEMO_TEMPLATES)
    assert tpl is not None and tpl["template_fields"]["trigger"] == "пробуждения"
    assert tpl["template_fields"]["is_focus"] is False
    assert create_form_template("unknown", DEMO_TEMPLATES) is None

    # ФТ-1.4: фильтр и сортировка
    res = filter_and_sort_habits(DEMO_HABITS, tab="replacement")
    assert res["counts"] == {"all": 3, "useful": 2, "replacement": 1}
    assert res["selected"] == "replacement"
    assert filter_and_sort_habits(DEMO_HABITS, tab="bad")["selected"] == "all"
    assert filter_and_sort_habits(DEMO_HABITS)["habits"][0]["is_focus"] is True

    print("habits_manager: все проверки пройдены ✓")
