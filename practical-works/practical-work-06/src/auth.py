"""
Модуль авторизации и регистрации для сервиса «бережно».
Отвечает за:
- проверку введённых данных;
- безопасное хеширование паролей (без хранения пароля в открытом виде);
- регистрацию, вход и выход из аккаунта через Flask-сессии;
- защиту приватных страниц декоратором @login_required.
"""

from functools import wraps
import re
from flask import redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

# Импортируем модуль базы данных. Если Андрей ещё не закончил database.py,
# файл auth.py всё равно можно запустить отдельно для самопроверки.
try:
    import database
except ImportError:
    database = None


# Логин: от 3 до 50 символов, латиница, цифры и базовые знаки (подходит и для email)
LOGIN_PATTERN = re.compile(r"^[a-zA-Z0-9._@+-]{3,50}$")
MIN_PASSWORD_LENGTH = 6


# ---------------------------------------------------------------------------
# 1. Чистая логика валидации и работы с пользователями
# ---------------------------------------------------------------------------

def normalize_login(raw_login: str) -> str:
    """Убирает лишние пробелы и приводит логин к нижнему регистру."""
    return (raw_login or "").strip().lower()


def validate_registration_data(
    name: str,
    login: str,
    password: str,
    password_confirm: str | None = None,
) -> str | None:
    """
    Проверяет поля формы регистрации.
    Возвращает текст ошибки или None, если всё заполнено корректно.
    """
    clean_name = (name or "").strip()
    clean_login = normalize_login(login)

    if len(clean_name) < 2 or len(clean_name) > 50:
        return "Имя должно содержать от 2 до 50 символов."

    if not LOGIN_PATTERN.match(clean_login):
        return (
            "Логин должен быть от 3 до 50 символов и содержать только "
            "латинские буквы, цифры или знаки . _ @ + -"
        )

    if len(password or "") < MIN_PASSWORD_LENGTH:
        return f"Пароль должен быть не короче {MIN_PASSWORD_LENGTH} символов."

    if password_confirm is not None and password != password_confirm:
        return "Пароли не совпадают. Проверь ввод ещё раз."

    return None


def register_user(
    name: str,
    login: str,
    password: str,
    password_confirm: str | None = None,
    db=None,
) -> dict:
    """
    Регистрирует нового пользователя в БД.
    Возвращает словарь: {"ok": bool, "user": dict | None, "error": str | None}.
    """
    db = db or database
    if db is None:
        return {"ok": False, "user": None, "error": "База данных ещё не подключена."}

    error = validate_registration_data(name, login, password, password_confirm)
    if error:
        return {"ok": False, "user": None, "error": error}

    clean_name = name.strip()
    clean_login = normalize_login(login)

    # Проверяем, не занят ли логин
    if db.get_user_by_login(clean_login):
        return {
            "ok": False,
            "user": None,
            "error": "Пользователь с таким логином уже существует. Попробуй войти.",
        }

    # Хешируем пароль (соль добавляется автоматически внутри werkzeug)
    password_hash = generate_password_hash(password)
    created = db.create_user(clean_name, clean_login, password_hash)

    # Поддерживаем оба варианта возврата из database.create_user: словарь или int (user_id)
    if isinstance(created, dict):
        user = created
    else:
        user = db.get_user_by_id(created)

    return {"ok": True, "user": user, "error": None}


def authenticate_user(login: str, password: str, db=None) -> dict:
    """
    Проверяет логин и пароль при входе.
    Возвращает словарь: {"ok": bool, "user": dict | None, "error": str | None}.
    """
    db = db or database
    if db is None:
        return {"ok": False, "user": None, "error": "База данных ещё не подключена."}

    clean_login = normalize_login(login)
    if not clean_login or not password:
        return {"ok": False, "user": None, "error": "Введи логин и пароль."}

    user = db.get_user_by_login(clean_login)
    # Одинаковый текст ошибки при неверном логине и неверном пароле —
    # так нельзя перебором узнать, какие аккаунты есть в базе.
    if not user or not check_password_hash(user["password_hash"], password):
        return {"ok": False, "user": None, "error": "Неверный логин или пароль."}

    return {"ok": True, "user": user, "error": None}


def get_current_user(db=None) -> dict | None:
    """Возвращает словарь текущего вошедшего пользователя или None."""
    db = db or database
    user_id = session.get("user_id")
    if not user_id or db is None:
        return None
    return db.get_user_by_id(user_id)


# ---------------------------------------------------------------------------
# 2. Декоратор защиты маршрутов
# ---------------------------------------------------------------------------

def login_required(view_func):
    """
    Защищает страницы, доступные только после входа.
    Если в сессии нет действующего пользователя — перенаправляет на /auth.
    """
    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        user = get_current_user()
        if user is None:
            session.pop("user_id", None)
            return redirect(url_for("auth"), code=303)
        return view_func(*args, **kwargs)

    return wrapped_view


# ---------------------------------------------------------------------------
# 3. Регистрация маршрутов Flask (подключается в app.py одной строкой)
# ---------------------------------------------------------------------------

def init_auth(app):
    """
    Подключает маршруты /auth, /login, /register и /logout к приложению Flask.
    Имена endpoint сохранены точно такими же, как в шаблонах (url_for('logout') и др.).
    """

    @app.get("/auth")
    def auth():
        if get_current_user() is not None:
            return redirect(url_for("today"), code=303)

        active_tab = request.args.get("tab", "login")
        if active_tab not in ("login", "register"):
            active_tab = "login"

        return render_template(
            "auth.html",
            active_tab=active_tab,
            error=None,
            form_login="",
            form_name="",
        )

    @app.post("/login")
    def login():
        raw_login = request.form.get("login", "")
        password = request.form.get("password", "")

        result = authenticate_user(raw_login, password)
        if not result["ok"]:
            return (
                render_template(
                    "auth.html",
                    active_tab="login",
                    error=result["error"],
                    form_login=raw_login.strip(),
                    form_name="",
                ),
                400,
            )

        session.clear()
        session["user_id"] = result["user"]["id"]
        return redirect(url_for("today"), code=303)

    @app.post("/register")
    def register():
        raw_name = request.form.get("name", "")
        raw_login = request.form.get("login", "")
        password = request.form.get("password", "")
        # Поле подтверждения пароля проверяется только если оно есть в HTML-форме
        password_confirm = (
            request.form.get("password_confirm")
            if "password_confirm" in request.form
            else None
        )

        result = register_user(raw_name, raw_login, password, password_confirm)
        if not result["ok"]:
            return (
                render_template(
                    "auth.html",
                    active_tab="register",
                    error=result["error"],
                    form_login=raw_login.strip(),
                    form_name=raw_name.strip(),
                ),
                400,
            )

        session.clear()
        session["user_id"] = result["user"]["id"]
        return redirect(url_for("today"), code=303)

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        session.clear()
        return redirect(url_for("auth"), code=303)


# ---------------------------------------------------------------------------
# 4. Локальная самопроверка (запуск: python auth.py)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    class _FakeDB:
        """Временная имитация database.py для проверки auth.py без SQLite."""
        def __init__(self):
            self._users = {}
            self._next_id = 1

        def create_user(self, name, login, password_hash):
            user = {
                "id": self._next_id,
                "name": name,
                "login": login,
                "password_hash": password_hash,
            }
            self._users[self._next_id] = user
            self._next_id += 1
            return user["id"]

        def get_user_by_login(self, login):
            for user in self._users.values():
                if user["login"] == login:
                    return user
            return None

        def get_user_by_id(self, user_id):
            return self._users.get(user_id)

    fake_db = _FakeDB()

    # 1. Успешная регистрация
    res = register_user("Евгений", "Evgeniy_01", "secret123", db=fake_db)
    assert res["ok"] is True
    assert res["user"]["login"] == "evgeniy_01"
    assert res["user"]["password_hash"] != "secret123"  # пароль захеширован

    # 2. Запрет повторной регистрации того же логина
    dup = register_user("Другой", "evgeniy_01", "secret123", db=fake_db)
    assert dup["ok"] is False

    # 3. Короткий пароль отклоняется
    short = register_user("Анна", "anna", "123", db=fake_db)
    assert short["ok"] is False

    # 4. Успешный вход (регистр логина не важен)
    ok_login = authenticate_user("  EVGENIY_01 ", "secret123", db=fake_db)
    assert ok_login["ok"] is True

    # 5. Неверный пароль отклоняется
    bad_login = authenticate_user("evgeniy_01", "wrongpass", db=fake_db)
    assert bad_login["ok"] is False

    print("Все проверки auth.py успешно пройдены!")