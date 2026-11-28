"""Модуль 2. algorithms/daily_planner.py — План на день, фокус и прогресс.

Требования ТЗ: ФТ-2.1, ФТ-2.2, ФТ-2.3, ФТ-3.2.
Экран: «Сегодня» (главная страница).

Структура отметки выполнения (dict):
    {"habit_id": int, "date": "ГГГГ-ММ-ДД", "completed": bool}
"""

from __future__ import annotations

from datetime import date


def get_today_plan(habits: list[dict], logs: list[dict], today: str | None = None) -> list[dict]:
    """Строит план на сегодня из активных привычек.

    Фокусные привычки (is_focus == True) идут первыми, затем остальные
    по имени. К каждой привычке добавляются поля "done" (выполнена ли
    сегодня) и "formula" (если не собрана — собирается из trigger/action).

    Args:
        habits: список привычек.
        logs: список отметок выполнения.
        today: дата "ГГГГ-ММ-ДД"; по умолчанию — сегодня.

    Returns:
        list[dict]: план на день.
    """
    from algorithms.habits_manager import build_trigger_formula

    today = today or date.today().isoformat()
    done_ids = {log["habit_id"] for log in logs
                if log.get("date") == today and log.get("completed", True)}
    active = [h for h in habits if h.get("is_active", True)]
    active.sort(key=lambda h: (not h.get("is_focus", False), h.get("name", "").lower()))
    plan = []
    for habit in active:
        item = dict(habit)
        item["done"] = item["id"] in done_ids
        if not item.get("formula"):
            item["formula"] = build_trigger_formula(item.get("trigger", ""), item.get("action", ""))
        plan.append(item)
    return plan


def calculate_progress(plan: list[dict]) -> dict:
    """Считает прогресс дня по плану.

    Returns:
        dict: {"total": int, "done": int, "percent": int,
               "is_complete": bool}
    """
    total = len(plan)
    done = sum(1 for item in plan if item.get("done"))
    percent = round(done / total * 100) if total else 0
    return {"total": total, "done": done, "percent": percent,
            "is_complete": total > 0 and done == total}


def select_focus_habit(plan: list[dict]) -> dict | None:
    """Выбирает главную фокусную привычку дня.

    Возвращает первую невыполненную фокусную привычку; если все фокусные
    выполнены — первую фокусную; если фокусных нет — None.

    Args:
        plan: план на день из get_today_plan().

    Returns:
        dict | None: фокусная привычка или None.
    """
    focus = [item for item in plan if item.get("is_focus")]
    if not focus:
        return None
    for item in focus:
        if not item.get("done"):
            return item
    return focus[0]


def format_plan_for_display(plan: list[dict], progress: dict) -> str:
    """Формирует текстовое представление плана для экрана «Сегодня».

    Args:
        plan: план на день.
        progress: результат calculate_progress().

    Returns:
        str: многострочный текст плана.
    """
    lines = [f"План на сегодня: выполнено {progress['done']} из {progress['total']} "
             f"({progress['percent']}%)", ""]
    if not plan:
        lines.append("Активных привычек пока нет. Создайте первую!")
    for item in plan:
        mark = "✓" if item.get("done") else "○"
        focus = " ★ фокус" if item.get("is_focus") else ""
        lines.append(f"{mark} {item.get('name', '')}{focus}")
        if item.get("formula"):
            lines.append(f"    {item['formula']}")
    if progress.get("is_complete"):
        lines.append("\nВсе привычки на сегодня выполнены. Отличная работа!")
    return "\n".join(lines)


if __name__ == "__main__":
    from algorithms.habits_manager import DEMO_HABITS

    today = date.today().isoformat()
    logs = [{"habit_id": 1, "date": today, "completed": True}]
    plan = get_today_plan(DEMO_HABITS, logs)
    progress = calculate_progress(plan)
    assert progress == {"total": 3, "done": 1, "percent": 33, "is_complete": False}
    assert plan[0]["is_focus"] is True and plan[0]["done"] is True
    assert select_focus_habit(plan) is None or select_focus_habit(plan)["id"] == 1
    print(format_plan_for_display(plan, progress))
    print("daily_planner: все проверки пройдены ✓")
