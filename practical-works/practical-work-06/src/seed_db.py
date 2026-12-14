"""Ручное идемпотентное наполнение SQLite тестовыми персонами.

Запуск из practical-work-06/src:
    python seed_db.py
    python seed_db.py --reset
"""
import argparse
import json
import os
from pathlib import Path

from werkzeug.security import generate_password_hash

import database


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_PASSWORD = "BerezhnoDemo2026!"


def seed_database(reset=False):
    data_path = BASE_DIR / "data" / "seed_demo.json"
    payload = json.loads(data_path.read_text(encoding="utf-8"))

    db_path = Path(
        os.environ.get(
            "DATABASE_PATH",
            BASE_DIR / "instance" / "berezhno.db"
        )
    )
    db_path.parent.mkdir(parents=True, exist_ok=True)
    database.DB_PATH = db_path
    database.init_db()

    print("Тестовые учётные записи (пароль для новых аккаунтов одинаковый):")
    for person in payload.get("users", []):
        login = person["login"]
        existing = database.get_user_by_login(login)

        if existing and not reset:
            print(f"  {login}: пропущен — пользователь уже существует")
            continue

        if existing and reset:
            with database.get_connection() as conn:
                conn.execute("DELETE FROM users WHERE id = ?", (existing["id"],))

        user_id = database.create_user(
            person["name"],
            login,
            generate_password_hash(DEFAULT_PASSWORD)
        )
        database.save_user_schedule(
            user_id,
            person.get("work_days", [0, 1, 2, 3, 4, 5, 6]),
            person.get("reminders", True)
        )

        habit_ids = {}
        for habit in person.get("habits", []):
            data = {
                key: value for key, value in habit.items()
                if key != "key"
            }
            data.setdefault("is_focus", False)
            habit_id = database.save_habit(user_id, data)
            if habit_id is None:
                raise RuntimeError(f"Не удалось сохранить привычку {habit.get('name')!r}")
            habit_ids[habit["key"]] = habit_id

        for log in person.get("logs", []):
            habit_id = habit_ids.get(log.get("habit_key"))
            if habit_id is None:
                continue
            saved = database.upsert_habit_log(
                user_id,
                habit_id,
                log["log_date"],
                log["status"],
                log.get("reason")
            )
            if not saved:
                raise RuntimeError(f"Не удалось сохранить отметку {log!r}")

        for pause in person.get("pauses", []):
            database.create_pause(
                user_id,
                pause["start_date"],
                pause["end_date"],
                pause.get("today")
            )

        print(f"  {login}: {DEFAULT_PASSWORD}")

    print(f"База данных: {db_path}")
    print("Готово.")


def main():
    parser = argparse.ArgumentParser(description="Наполнение тестовой базы «бережно».")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="удалить существующих тестовых пользователей и загрузить их заново"
    )
    args = parser.parse_args()
    seed_database(reset=args.reset)


if __name__ == "__main__":
    main()
