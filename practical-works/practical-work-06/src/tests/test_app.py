"""Интеграционные проверки рабочего Flask + SQLite приложения.

Запуск из practical-works/practical-work-06/src:
    python -W default -m pytest -q
"""
from datetime import timedelta
import re

import pytest
from flask import abort
from werkzeug.security import generate_password_hash

import database
from app import create_app, current_date


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        "TESTING": True,
        "PROPAGATE_EXCEPTIONS": False,
        "SECRET_KEY": "test-secret-key-for-healthy-cats",
        "DATABASE_PATH": str(tmp_path / "test.db"),
        "TIMEZONE": "Europe/Moscow",
    })
    app_context = app.app_context()
    app_context.push()
    try:
        yield app
    finally:
        app_context.pop()


@pytest.fixture()
def user_id(app):
    user_id = database.create_user(
        "Тестовый пользователь",
        "tester",
        generate_password_hash("SafePassword123!")
    )
    # Тесты не должны зависеть от того, на какой день недели попал запуск CI.
    database.save_user_schedule(user_id, list(range(7)), True)
    return user_id


@pytest.fixture()
def client(app, user_id):
    client = app.test_client()
    client.get("/auth")
    token = csrf_token(client)
    response = client.post(
        "/login",
        data={
            "csrf_token": token,
            "login": "tester",
            "password": "SafePassword123!",
        },
    )
    assert response.status_code == 303
    return client


def csrf_token(client):
    with client.session_transaction() as session:
        token = session.get("csrf_token")
    if token:
        return token
    client.get("/auth")
    with client.session_transaction() as session:
        return session["csrf_token"]


def post(client, path, data=None, *, headers=None, follow_redirects=False):
    payload = dict(data or {})
    payload.setdefault("csrf_token", csrf_token(client))
    return client.post(
        path, data=payload, headers=headers or {},
        follow_redirects=follow_redirects
    )


def habit_data(**updates):
    values = {
        "name": "Зарядка утром",
        "type": "useful",
        "trigger": "умывания",
        "action": "сделаю зарядку",
        "period": "morning",
        "goal": "5 минут",
        "minimum": "1 минута",
        "days": [str(day) for day in range(7)],
        "is_focus": "on",
    }
    values.update(updates)
    return values


def create_habit(user_id, **updates):
    form = {
        **habit_data(**updates),
        "days": list(range(7)),
        "is_focus": updates.get("is_focus", True),
    }
    habit_id = database.save_habit(user_id, form)
    assert habit_id is not None
    return habit_id


def test_import_and_factory_do_not_create_database_in_source_directory(app):
    assert database.DB_PATH == app.config["DATABASE_PATH"] or str(database.DB_PATH) == app.config["DATABASE_PATH"]
    assert str(database.DB_PATH).endswith("test.db")
    assert not (app.root_path and __import__("pathlib").Path(app.root_path, "berezhno.db").exists())


def test_auth_pages_are_public_and_private_pages_require_login(app):
    client = app.test_client()
    assert client.get("/auth").status_code == 200
    for path in ("/", "/today", "/habits", "/schedule", "/support", "/statistics", "/settings"):
        response = client.get(path)
        assert response.status_code == 302
        assert "/auth" in response.location


def test_registration_hashes_password_and_creates_settings(app):
    client = app.test_client()
    client.get("/auth?tab=register")
    response = post(
        client,
        "/register",
        {
            "name": "Новый пользователь",
            "login": "new_user",
            "password": "MyStrongPassword123!",
        },
    )
    assert response.status_code == 303
    user = database.get_user_by_login("new_user")
    assert user is not None
    assert user["password_hash"] != "MyStrongPassword123!"
    assert "MyStrongPassword123!" not in user["password_hash"]
    assert database.get_user_schedule(user["id"]) == {
        "work_days": [0, 1, 2, 3, 4, 5, 6],
        "reminders": True,
    }
    with client.session_transaction() as session:
        assert session["user_id"] == user["id"]


def test_registration_rejects_weak_password_and_duplicate_login(app, user_id):
    client = app.test_client()
    client.get("/auth?tab=register")
    weak = post(
        client, "/register",
        {"name": "Кто-то", "login": "newuser", "password": "123"}
    )
    assert weak.status_code == 400
    assert "Пароль должен содержать" in weak.get_data(as_text=True)

    duplicate = post(
        client, "/register",
        {"name": "Дубликат", "login": "tester", "password": "SafePassword123!"}
    )
    assert duplicate.status_code == 400
    assert "уже занят" in duplicate.get_data(as_text=True)


def test_login_rejects_wrong_password_and_accepts_correct_password(app, user_id):
    client = app.test_client()
    client.get("/auth")
    wrong = post(
        client, "/login",
        {"login": "tester", "password": "incorrect-password"}
    )
    assert wrong.status_code == 400
    assert "Не удалось войти" in wrong.get_data(as_text=True)

    client.get("/auth")
    correct = post(
        client, "/login",
        {"login": "tester", "password": "SafePassword123!"}
    )
    assert correct.status_code == 303
    with client.session_transaction() as session:
        assert session["user_id"] == user_id


def test_logout_is_post_and_clears_session(client):
    response = post(client, "/logout")
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert "user_id" not in session
    assert client.get("/today").status_code == 302


def test_create_edit_and_log_habit(client, user_id):
    created = post(client, "/habits/save", habit_data())
    assert created.status_code == 303
    assert created.location.endswith("/habits")

    habits = database.get_user_habits(user_id)
    assert len(habits) == 1
    habit_id = habits[0]["id"]
    assert habits[0]["name"] == "Зарядка утром"

    edit_page = client.get(f"/habits/{habit_id}/edit")
    assert edit_page.status_code == 200
    assert "Зарядка утром" in edit_page.get_data(as_text=True)

    edited = post(
        client, "/habits/save",
        habit_data(id=str(habit_id), name="Зарядка без спешки")
    )
    assert edited.status_code == 303
    assert database.get_habit_by_id(habit_id, user_id)["name"] == "Зарядка без спешки"

    today = current_date().isoformat()
    marked = post(client, f"/habits/{habit_id}/log", {"status": "done"})
    assert marked.status_code == 303
    logs = database.get_user_logs(user_id, today, today)
    assert len(logs) == 1
    assert logs[0]["status"] == "done"

    minimum = post(client, f"/habits/{habit_id}/log", {"status": "minimum"})
    assert minimum.status_code == 303
    assert database.get_user_logs(user_id, today, today)[0]["status"] == "minimum"

    reset = post(client, f"/habits/{habit_id}/log", {"status": "reset"})
    assert reset.status_code == 303
    assert database.get_user_logs(user_id, today, today) == []


def test_habit_type_filter_is_applied_server_side(client, user_id):
    create_habit(user_id, name="Утренняя прогулка", type="useful")
    create_habit(
        user_id,
        name="Замена вечерней ленты",
        type="replacement",
        replacement_plan="Открыть книгу на одной странице",
    )

    useful = client.get("/habits?type=useful").get_data(as_text=True)
    assert "Утренняя прогулка" in useful
    assert "Замена вечерней ленты" not in useful
    assert "Все" in useful
    assert "Полезные" in useful

    replacement = client.get("/habits?type=replacement").get_data(as_text=True)
    assert "Замена вечерней ленты" in replacement
    assert "Утренняя прогулка" not in replacement

    all_habits = client.get("/habits?type=all").get_data(as_text=True)
    assert "Утренняя прогулка" in all_habits
    assert "Замена вечерней ленты" in all_habits


def test_stale_user_session_keeps_csrf_token_for_next_login(app, user_id):
    client = app.test_client()
    client.get("/auth")
    with client.session_transaction() as session:
        session["user_id"] = 999999
        old_csrf = session["csrf_token"]

    response = client.get("/auth")
    assert response.status_code == 200
    with client.session_transaction() as session:
        assert session.get("csrf_token") == old_csrf
        assert "user_id" not in session

    logged_in = post(
        client, "/login",
        {"login": "tester", "password": "SafePassword123!"},
    )
    assert logged_in.status_code == 303
    with client.session_transaction() as session:
        assert session.get("user_id") == user_id


@pytest.mark.parametrize(
    ("updates", "expected_label"),
    [
        ({"name": ""}, "Название"),
        ({"goal": ""}, "Обычный шаг"),
        ({"minimum": ""}, "Минимальный шаг"),
        ({"days": []}, "день недели"),
        ({"type": "replacement", "replacement_plan": ""}, "План замены"),
    ],
)
def test_habit_validation_has_russian_field_names(client, updates, expected_label):
    response = post(client, "/habits/save", habit_data(**updates))
    assert response.status_code == 400
    assert expected_label in response.get_data(as_text=True)


def test_habit_text_is_escaped(client):
    payload = '<script>alert("x")</script>'
    response = post(client, "/habits/save", habit_data(name=payload), follow_redirects=True)
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert payload not in html
    assert "&lt;script&gt;" in html


def test_foreign_habit_id_returns_404_on_edit_and_log(app, client, user_id):
    other_id = database.create_user(
        "Другой пользователь", "other",
        generate_password_hash("OtherPassword123!")
    )
    foreign_habit_id = create_habit(other_id, name="Чужая привычка")

    assert client.get(f"/habits/{foreign_habit_id}/edit").status_code == 404
    response = post(
        client, f"/habits/{foreign_habit_id}/log", {"status": "done"}
    )
    assert response.status_code == 404
    assert database.get_user_logs(other_id) == []


def test_database_helpers_reject_foreign_habit_before_focus_reset(app, user_id):
    own_focus_id = create_habit(user_id, name="Мой фокус", is_focus=True)
    other_id = database.create_user(
        "Владелец", "owner",
        generate_password_hash("OtherPassword123!")
    )
    foreign_id = create_habit(other_id, name="Чужой фокус", is_focus=True)

    malicious_update = habit_data(
        id=foreign_id,
        name="Попытка захвата",
        is_focus=True,
    )
    assert database.save_habit(user_id, malicious_update) is None
    assert database.get_habit_by_id(own_focus_id, user_id)["is_focus"] is True
    assert database.upsert_habit_log(
        user_id, foreign_id, current_date().isoformat(), "done"
    ) is False


def test_today_page_uses_real_user_data_and_dynamic_date(client, user_id):
    create_habit(user_id, name="Прогулка")
    response = client.get("/today")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Тестовый пользователь" in html
    assert "Прогулка" in html
    assert f"{current_date().day} " in html
    assert 'data-plan-paused="false"' in html


def test_pause_today_blocks_habit_marking_and_resume_reenables_it(client, user_id):
    habit_id = create_habit(user_id, name="Привычка на сегодня")
    today = current_date().isoformat()
    response = post(
        client, "/schedule/save",
        {"intent": "pause", "duration": "today", "days": [str(i) for i in range(7)]}
    )
    assert response.status_code == 303
    assert len(database.get_user_pauses(user_id)) == 1
    assert client.get("/today").get_data(as_text=True).find('data-plan-paused="true"') >= 0

    blocked = post(client, f"/habits/{habit_id}/log", {"status": "done"})
    assert blocked.status_code == 303
    assert database.get_user_logs(user_id, today, today) == []

    resumed = post(
        client, "/schedule/save",
        {"intent": "resume", "days": [str(i) for i in range(7)]}
    )
    assert resumed.status_code == 303
    marked = post(client, f"/habits/{habit_id}/log", {"status": "done"})
    assert marked.status_code == 303
    assert database.get_user_logs(user_id, today, today)[0]["status"] == "done"


def test_planned_pause_can_be_cancelled_early_without_erasing_history(client, user_id):
    today = current_date()
    old_start = (today - timedelta(days=5)).isoformat()
    old_end = (today - timedelta(days=2)).isoformat()
    database.create_pause(user_id, old_start, old_end, today.isoformat())

    start = (today + timedelta(days=1)).isoformat()
    end = (today + timedelta(days=4)).isoformat()
    planned = post(
        client, "/schedule/save",
        {
            "intent": "pause",
            "duration": "dates",
            "start": start,
            "end": end,
            "days": [str(i) for i in range(7)],
        }
    )
    assert planned.status_code == 303
    pauses = database.get_user_pauses(user_id)
    assert any(pause["start_date"] == start and pause["is_active"] == 1 for pause in pauses)

    schedule_page = client.get("/schedule").get_data(as_text=True)
    assert "Пауза запланирована" in schedule_page
    assert "Отменить паузу" in schedule_page
    assert start in schedule_page
    assert end in schedule_page

    cancelled = post(
        client, "/schedule/save",
        {"intent": "resume", "days": [str(i) for i in range(7)]}
    )
    assert cancelled.status_code == 303
    pauses = database.get_user_pauses(user_id)
    previous = next(pause for pause in pauses if pause["start_date"] == old_start)
    future = next(pause for pause in pauses if pause["start_date"] == start)
    assert previous["is_active"] == 1
    assert future["is_active"] == 0

def test_pause_validation_rejects_unreasonably_long_period(client, user_id):
    response = post(client, "/schedule/save", {
        "intent": "pause", "duration": "dates",
        "start": "1900-01-01", "end": "2099-01-01",
        "days": [str(i) for i in range(7)],
    })
    assert response.status_code == 400
    assert database.get_user_pauses(user_id) == []


def test_deactivating_current_pause_keeps_historical_interval(app, user_id):
    today = current_date()
    start = (today - timedelta(days=2)).isoformat()
    end = (today + timedelta(days=3)).isoformat()
    pause_id = database.create_pause(user_id, start, end, today.isoformat())

    database.deactivate_pauses(user_id, today.isoformat())
    pause = next(row for row in database.get_user_pauses(user_id) if row["id"] == pause_id)
    assert pause["is_active"] == 1
    assert pause["end_date"] == today.isoformat()


def test_pause_validation_rejects_entirely_past_period_without_saving_settings(client, user_id):
    today = current_date()
    before = database.get_user_schedule(user_id)
    start = (today - timedelta(days=4)).isoformat()
    end = (today - timedelta(days=2)).isoformat()
    response = post(
        client, "/schedule/save",
        {
            "intent": "pause",
            "duration": "dates",
            "start": start,
            "end": end,
            "days": ["1"],
        }
    )
    assert response.status_code == 400
    assert "прошлом" in response.get_data(as_text=True)
    assert database.get_user_schedule(user_id) == before
    assert database.get_user_pauses(user_id) == []


def test_support_skip_persists_reason_in_habit_log(client, user_id):
    habit_id = create_habit(user_id, name="Фокус поддержки")
    response = post(
        client, "/support/skip", {"reason": "energy"}
    )
    assert response.status_code == 303
    logs = database.get_user_logs(
        user_id, current_date().isoformat(), current_date().isoformat()
    )
    log = next(row for row in logs if row["habit_id"] == habit_id)
    assert log["status"] == "skipped"
    assert log["reason"] == "energy"


def test_statistics_schedule_and_settings_render(client, user_id):
    create_habit(user_id, name="Ежедневная привычка")
    for path in ("/schedule", "/statistics", "/settings", "/habits"):
        response = client.get(path)
        try:
            assert response.status_code == 200
            html = response.get_data(as_text=True)
        finally:
            response.close()
        assert "бережно" in html
    stats = client.get("/statistics").get_data(as_text=True)
    assert str(current_date().year) in stats


def test_csrf_rejects_missing_or_invalid_form_token_and_renders_russian_error(client):
    response = client.post(
        "/habits/save", data=habit_data(), headers={}
    )
    assert response.status_code == 400
    assert "Форма устарела" in response.get_data(as_text=True)

    bad = client.post(
        "/habits/save",
        data={"csrf_token": "", **habit_data()},
        headers={"X-CSRF-Token": "bad"},
    )
    assert bad.status_code == 400


def test_csrf_accepts_json_header_for_ai_route(client, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("FALLBACK_LLM_API_KEY", raising=False)
    token = csrf_token(client)
    response = client.post(
        "/api/ai/analyze-miss",
        json={"reason": "energy"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["source"] == "fallback"
    assert body["advice"]


def test_ai_json_route_rejects_missing_header_token(client):
    response = client.post(
        "/api/ai/analyze-miss", json={"reason_id": "energy"}
    )
    assert response.status_code == 400


def test_russian_error_pages_for_400_404_405_and_500(app):
    # Добавляем тестовый маршрут до первого запроса: Flask запрещает
    # менять карту маршрутов после начала обработки запросов.
    app.add_url_rule("/force-error", "force_error", lambda: abort(500))
    client = app.test_client()
    client.get("/auth")

    assert client.get("/missing-route").status_code == 404
    missing = client.get("/missing-route").get_data(as_text=True)
    assert "Похоже, такой страницы" in missing

    method = client.get("/habits/1/log")
    assert method.status_code == 405
    assert "действие недоступно" in method.get_data(as_text=True)

    invalid = client.post("/habits/save", data={"name": "x"})
    assert invalid.status_code == 400
    assert "Форма устарела" in invalid.get_data(as_text=True)

    server_error = client.get("/force-error")
    assert server_error.status_code == 500
    assert "Что-то пошло не так" in server_error.get_data(as_text=True)


def test_logout_and_login_preserve_database_data(app, client, user_id):
    habit_id = create_habit(user_id, name="Сохраняемая привычка")
    today = current_date().isoformat()
    database.upsert_habit_log(user_id, habit_id, today, "done")

    logged_out = post(client, "/logout")
    assert logged_out.status_code == 302

    client.get("/auth")
    logged_in = post(
        client, "/login",
        {"login": "tester", "password": "SafePassword123!"}
    )
    assert logged_in.status_code == 303
    assert database.get_habit_by_id(habit_id, user_id) is not None
    assert database.get_user_logs(user_id, today, today)[0]["status"] == "done"


def test_two_app_instances_use_their_own_database_path(tmp_path):
    first_path = tmp_path / "first.db"
    second_path = tmp_path / "second.db"
    first_app = create_app({
        "TESTING": True, "SECRET_KEY": "first-key",
        "DATABASE_PATH": str(first_path),
    })
    first_user = database.create_user(
        "Первый", "first",
        generate_password_hash("FirstPassword123!")
    )
    second_app = create_app({
        "TESTING": True, "SECRET_KEY": "second-key",
        "DATABASE_PATH": str(second_path),
    })
    second_user = database.create_user(
        "Второй", "second",
        generate_password_hash("SecondPassword123!")
    )

    first_client = first_app.test_client()
    first_client.get("/auth")
    post(first_client, "/login", {"login": "first", "password": "FirstPassword123!"})
    first_client.get("/today")
    assert database.get_user_by_id(first_user) is not None

    second_client = second_app.test_client()
    second_client.get("/auth")
    post(second_client, "/login", {"login": "second", "password": "SecondPassword123!"})
    second_client.get("/today")
    assert database.get_user_by_id(second_user) is not None
    assert first_path.exists()
    assert second_path.exists()
    assert first_path != second_path


def test_assets_are_served_without_demo_or_auth_database_lookup(client):
    for path in (
        "/static/css/style.css",
        "/static/css/motion.css",
        "/static/js/main.js",
        "/static/js/motion.js",
        "/static/js/today.js",
    ):
        response = client.get(path)
        try:
            assert response.status_code == 200
            response.get_data()
        finally:
            response.close()

def test_default_work_days_are_all_week(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "days.db")
    database.init_db()
    user_id = database.create_user("Тест", "tester_week", "hash")
    schedule = database.get_user_schedule(user_id)
    assert schedule["work_days"] == [0, 1, 2, 3, 4, 5, 6]


def test_new_habit_form_has_no_days_selected_by_default(client):
    html = client.get("/habits/new").get_data(as_text=True)
    day_inputs = re.findall(r'<input\b[^>]*\bname="days"[^>]*>', html)
    assert len(day_inputs) == 7
    assert all("checked" not in tag for tag in day_inputs)


def test_delete_own_habit_and_forbid_foreign_delete(app, client, user_id):
    own_id = create_habit(user_id, name="Привычка на удаление")
    today = current_date().isoformat()
    assert database.upsert_habit_log(user_id, own_id, today, "done") is True

    # Кнопка удаления присутствует на списке привычек и на странице редактирования.
    assert f"/habits/{own_id}/delete" in client.get("/habits").get_data(as_text=True)
    assert f"/habits/{own_id}/delete" in client.get(f"/habits/{own_id}/edit").get_data(as_text=True)

    # Чужую привычку нельзя удалить ни через маршрут, ни напрямую через helper БД.
    other_id = database.create_user(
        "Другой пользователь",
        "other_delete",
        generate_password_hash("OtherPassword123!"),
    )
    foreign_id = create_habit(other_id, name="Чужая привычка")
    assert database.upsert_habit_log(other_id, foreign_id, today, "done") is True

    assert post(client, f"/habits/{foreign_id}/delete").status_code == 404
    assert database.delete_habit(foreign_id, user_id) is False
    assert database.get_habit_by_id(foreign_id, other_id) is not None
    assert len(database.get_user_logs(other_id, today, today)) == 1

    # GET и POST без CSRF отклоняются, привычка остаётся в базе.
    assert client.get(f"/habits/{own_id}/delete").status_code == 405
    assert client.post(f"/habits/{own_id}/delete").status_code == 400
    assert database.get_habit_by_id(own_id, user_id) is not None

    with client.session_transaction() as session:
        session["soft_habit_id"] = own_id
        session["soft_habit_date"] = today

    # Успешное удаление своей привычки вместе с её историей отметок (ON DELETE CASCADE).
    deleted = post(client, f"/habits/{own_id}/delete")
    assert deleted.status_code == 303
    assert deleted.location.endswith("/habits")
    assert database.get_habit_by_id(own_id, user_id) is None
    assert database.get_user_habits(user_id) == []
    assert database.get_user_logs(user_id) == []

    with client.session_transaction() as session:
        assert "soft_habit_id" not in session

    # Повторное удаление уже удалённой привычки возвращает 404,
    # а основные экраны корректно открываются с 0 привычек.
    assert post(client, f"/habits/{own_id}/delete").status_code == 404
    for path in ("/today", "/habits", "/statistics"):
        assert client.get(path).status_code == 200
