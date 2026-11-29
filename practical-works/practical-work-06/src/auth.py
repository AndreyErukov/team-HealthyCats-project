"""Регистрация, вход и защита приватных маршрутов."""
from functools import wraps
import re
import sqlite3

from flask import (
    abort, flash, g, redirect, render_template, request, session, url_for
)
from werkzeug.security import check_password_hash, generate_password_hash

import database


class AuthError(ValueError):
    """Ошибка проверки данных входа или регистрации."""


_LOGIN_RE = re.compile(r"^[A-Za-z0-9_.-]{3,80}$")


def register_user(name, login, password):
    name = (name or "").strip()
    login = (login or "").strip().lower()
    password = password or ""

    if not name or len(name) > 80:
        raise AuthError("Укажи имя длиной от 1 до 80 символов.")
    if not _LOGIN_RE.fullmatch(login):
        raise AuthError(
            "Логин должен содержать от 3 до 80 символов: латиницу, цифры, точку, дефис или подчёркивание."
        )
    if len(password) < 8 or len(password) > 128:
        raise AuthError("Пароль должен содержать от 8 до 128 символов.")

    try:
        return database.create_user(
            name, login, generate_password_hash(password)
        )
    except sqlite3.IntegrityError as exc:
        raise AuthError("Этот логин уже занят. Попробуй другой.") from exc


def authenticate_user(login, password):
    login = (login or "").strip().lower()
    password = password or ""
    if not login or not password:
        return None

    user = database.get_user_by_login(login)
    if not user:
        return None
    try:
        valid = check_password_hash(user["password_hash"], password)
    except (TypeError, ValueError):
        valid = False
    return user if valid else None


def login_required(view):
    """Перенаправляет неавторизованного пользователя на экран входа."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if getattr(g, "user", None) is None:
            flash("Сначала войди в свой аккаунт.", "info")
            return redirect(url_for("auth_page", tab="login"))
        return view(*args, **kwargs)
    return wrapped


def init_auth(app):
    """Регистрирует сессионную авторизацию и загружает текущего пользователя."""
    @app.before_request
    def load_current_user():
        if request.endpoint == "static":
            g.user = None
            return
        user_id = session.get("user_id")
        g.user = database.get_user_by_id(user_id) if user_id else None
        if user_id and g.user is None:
            session.pop("user_id", None)

    @app.get("/auth")
    def auth_page():
        if getattr(g, "user", None) is not None:
            return redirect(url_for("today"))
        tab = "register" if request.args.get("tab") == "register" else "login"
        return render_template("auth.html", tab=tab, error="")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return redirect(url_for("auth_page", tab="login"))
        user = authenticate_user(
            request.form.get("login"), request.form.get("password")
        )
        if user is None:
            return render_template(
                "auth.html", tab="login",
                error="Не удалось войти. Проверь логин и пароль."
            ), 400

        session.clear()
        session["user_id"] = user["id"]
        flash("С возвращением!", "success")
        return redirect(url_for("today"), code=303)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "GET":
            return redirect(url_for("auth_page", tab="register"))
        try:
            user_id = register_user(
                request.form.get("name"),
                request.form.get("login"),
                request.form.get("password")
            )
        except AuthError as exc:
            return render_template(
                "auth.html", tab="register", error=str(exc)
            ), 400

        session.clear()
        session["user_id"] = user_id
        flash("Аккаунт создан. Начнём с одного небольшого шага.", "success")
        return redirect(url_for("today"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        flash("Ты вышел из аккаунта.", "info")
        return redirect(url_for("auth_page"))
