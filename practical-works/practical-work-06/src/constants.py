"""Статические справочники интерфейса."""

DAYS = [
    {"value": 0, "letter": "П", "short": "Пн", "name": "Понедельник"},
    {"value": 1, "letter": "В", "short": "Вт", "name": "Вторник"},
    {"value": 2, "letter": "С", "short": "Ср", "name": "Среда"},
    {"value": 3, "letter": "Ч", "short": "Чт", "name": "Четверг"},
    {"value": 4, "letter": "П", "short": "Пт", "name": "Пятница"},
    {"value": 5, "letter": "С", "short": "Сб", "name": "Суббота"},
    {"value": 6, "letter": "В", "short": "Вс", "name": "Воскресенье"},
]

PERIODS = [
    {"id": "morning", "label": "Утро", "time": "06:00–12:00", "icon": "sunrise"},
    {"id": "day", "label": "День", "time": "12:00–18:00", "icon": "sun"},
    {"id": "evening", "label": "Вечер", "time": "18:00–23:59", "icon": "moon"},
]
