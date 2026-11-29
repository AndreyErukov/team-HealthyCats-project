"""JSON-разъёмы ИИ-помощника.

Внешний провайдер и API-ключ командой пока не выбраны. Поэтому эти маршруты
возвращают локальные подсказки из JSON и не отправляют персональные данные.
"""
import json
from pathlib import Path

from flask import jsonify, request

from auth import login_required

BASE_DIR = Path(__file__).resolve().parent


def _load_reasons():
    path = BASE_DIR / "data" / "miss_reasons.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def init_ai_routes(app):
    @app.post("/api/ai/analyze-miss")
    @login_required
    def analyze_miss_route():
        payload = request.get_json(silent=True) or {}
        reason_id = payload.get("reason_id")
        reason = next(
            (item for item in _load_reasons() if item.get("id") == reason_id),
            None
        )
        if reason is None:
            return jsonify(ok=False, error="Выбери причину из списка."), 400

        return jsonify(
            ok=True,
            title=reason["fallback_title"],
            advice=reason["fallback_advice"],
            source="local_fallback",
            is_ai=False,
        )

    @app.post("/api/ai/generate-habit")
    @login_required
    def generate_habit_route():
        # Точка подключения провайдера будет добавлена после согласования API.
        return jsonify(
            ok=False,
            available=False,
            message="Внешний ИИ-провайдер пока не настроен. Заполни форму или выбери шаблон."
        ), 503
