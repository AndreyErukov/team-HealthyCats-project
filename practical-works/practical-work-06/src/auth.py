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
from flask import flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

# Импортируем модуль базы данных. Если Андрей ещё не закончил database.py,
# файл auth.py всё равно можно запустить отдельно для самопроверки.
try:
    import database
except ImportError:
    database = None


# Логин: от 3 до 50 символов, латиница, цифры и базовые знаки (подходит и для email)
LOGIN_PATTERN = re.compile(r"^[a-zA-Z0-9._@+-]{3,50}$")
MIN_PASSWORD_LENGTH = 8
COMMON_WEAK_PASSWORDS = frozenset({
    "12345678",
    "123456789",
    "1234567890",
    "qwerty123",
    "qwertyui",
    "password",
    "password1",
    "password123",
    "admin123",
    "11111111",
    "00000000",
})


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

    raw_password = password or ""
    if len(raw_password) < MIN_PASSWORD_LENGTH or len(raw_password) > 128:
        return f"Пароль должен содержать от {MIN_PASSWORD_LENGTH} до 128 символов."

    has_letter = bool(re.search(r"[A-Za-zА-Яа-яЁё]", raw_password))
    has_digit = bool(re.search(r"\d", raw_password))
    if not (has_letter and has_digit):
        return "Пароль должен содержать хотя бы одну букву и одну цифру."

    lower_password = raw_password.lower()
    if lower_password in COMMON_WEAK_PASSWORDS or lower_password == clean_login:
        return "Этот пароль слишком простой. Придумай более надёжную комбинацию."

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
            "error": "Этот логин уже занят. Попробуй другой или войди.",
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
    valid = False
    if user:
        try:
            valid = check_password_hash(user["password_hash"], password)
        except (TypeError, ValueError):
            valid = False
    if not valid:
        return {"ok": False, "user": None, "error": "Не удалось войти. Проверь логин и пароль."}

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
        user = getattr(g, "user", None)
        if user is None:
            user = get_current_user()
            g.user = user
        if user is None:
            session.pop("user_id", None)
            flash("Сначала войди в свой аккаунт.", "info")
            return redirect(url_for("auth"))
        return view_func(*args, **kwargs)

    return wrapped_view


# ---------------------------------------------------------------------------
# 3. Регистрация маршрутов Flask (подключается в app.py одной строкой)
# ---------------------------------------------------------------------------

def init_auth(app):
    """
    Подключает маршруты /auth, /login, /register и /logout к приложению Flask.
    """

    @app.before_request
    def load_current_user():
        if request.endpoint == "static":
            g.user = None
            return
        user_id = session.get("user_id")
        g.user = database.get_user_by_id(user_id) if (user_id and database is not None) else None
        if user_id and g.user is None:
            session.pop("user_id", None)

    @app.get("/auth")
    def auth():
        if getattr(g, "user", None) is not None:
            return redirect(url_for("today"))

        tab = request.args.get("tab", "login")
        if tab not in ("login", "register"):
            tab = "login"

        return render_template(
            "auth.html",
            tab=tab,
            error="",
            form_login="",
            form_name="",
            form_remember=True,
        )

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return redirect(url_for("auth", tab="login"))

        raw_login = request.form.get("login", "")
        password = request.form.get("password", "")
        remember_me = request.form.get("remember_me") in ("1", "on", "true")

        result = authenticate_user(raw_login, password)
        if not result["ok"]:
            return (
                render_template(
                    "auth.html",
                    tab="login",
                    error=result["error"],
                    form_login=raw_login.strip(),
                    form_name="",
                    form_remember=remember_me,
                ),
                400,
            )

        session.clear()
        session.permanent = remember_me
        session["user_id"] = result["user"]["id"]
        flash("С возвращением!", "success")
        return redirect(url_for("today"), code=303)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "GET":
            return redirect(url_for("auth", tab="register"))

        raw_name = request.form.get("name", "")
        raw_login = request.form.get("login", "")
        password = request.form.get("password", "")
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
                    tab="register",
                    error=result["error"],
                    form_login=raw_login.strip(),
                    form_name=raw_name.strip(),
                    form_remember=True,
                ),
                400,
            )

        session.clear()
        session.permanent = True
        session["user_id"] = result["user"]["id"]
        flash("Аккаунт создан. Начнём с одного небольшого шага.", "success")
        return redirect(url_for("today"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        flash("Ты вышел из аккаунта.", "info")
        return redirect(url_for("auth"))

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
