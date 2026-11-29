"""Browser smoke test for the authenticated SQLite application.

Prepare the local database with `python seed_db.py --reset`, start
`python app.py`, then run `python tests/smoke_browser.py`.
"""
import os

from playwright.sync_api import sync_playwright, expect


BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:5000").rstrip("/")
LOGIN = os.environ.get("E2E_LOGIN", "artem")
PASSWORD = os.environ.get("E2E_PASSWORD", "BerezhnoDemo2026!")
PAGES = (
    "/today",
    "/habits",
    "/habits/new",
    "/support",
    "/statistics",
    "/schedule",
    "/settings",
)


def sign_in(page):
    response = page.goto(BASE_URL + "/auth")
    assert response and response.status == 200
    page.locator("#login-username").fill(LOGIN)
    page.locator("#login-password").fill(PASSWORD)
    page.locator('form[action="/login"] button[type="submit"]').click()
    page.wait_for_url("**/today")
    expect(page.locator(".daily-plan")).to_be_visible()


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            locale="ru-RU",
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        sign_in(page)

        for path in PAGES:
            response = page.goto(BASE_URL + path)
            assert response and response.status == 200, path
            expect(page.locator("html")).to_have_attribute("lang", "ru")
            expect(page.locator("body")).to_be_visible()

        page.goto(BASE_URL + "/today")
        expect(page.locator(".daily-plan")).to_be_visible()
        expect(page.locator(".plan-counter")).to_be_visible()

        # Отмечаем первую доступную задачу, если сегодня не действует пауза.
        if page.locator('.daily-plan[data-plan-paused="false"]').count():
            pending = page.locator('[data-task-status="pending"]').first
            if pending.count():
                done_button = pending.locator('button[name="status"][value="done"]')
                minimum_button = pending.locator('button[name="status"][value="minimum"]')
                selected_status = "done" if done_button.count() else "minimum"
                button = done_button if selected_status == "done" else minimum_button
                if button.count():
                    button.click()
                    page.wait_for_load_state("networkidle")
                    expect(pending).to_have_attribute(
                        "data-task-status", selected_status
                    )

        # Проверяем адаптивную ширину без горизонтального переполнения.
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(BASE_URL + "/today")
        overflow = page.evaluate(
            "document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        assert not overflow, "Страница не должна иметь горизонтальное переполнение"

        browser.close()
        assert not errors, errors
    print("OK: вход, приватные страницы, локальные ресурсы и дневной план")


if __name__ == "__main__":
    main()
