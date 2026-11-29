"""Authenticated browser checks for motion and progressive enhancement.

Prepare test accounts with `python seed_db.py --reset`, start `python app.py`,
then run `python tests/motion_browser.py`.
"""
import os

from playwright.sync_api import expect, sync_playwright


BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:5000").rstrip("/")
LOGIN = os.environ.get("E2E_LOGIN", "artem")
PASSWORD = os.environ.get("E2E_PASSWORD", "BerezhnoDemo2026!")


def sign_in(page):
    response = page.goto(BASE_URL + "/auth")
    assert response and response.status == 200
    page.locator("#login-username").fill(LOGIN)
    page.locator("#login-password").fill(PASSWORD)
    page.locator('form[action="/login"] button[type="submit"]').click()
    page.wait_for_url("**/today")


def main():
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            locale="ru-RU",
        )
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        sign_in(page)

        page.goto(BASE_URL + "/today")
        expect(page.locator(".daily-plan")).to_be_visible()
        expect(page.locator(".plan-counter")).to_be_visible()

        # Проверяем, что progressive enhancement не отключил обычную форму.
        first_form = page.locator("form[data-habit-log]").first
        if first_form.count() and page.locator('.daily-plan[data-plan-paused="false"]').count():
            task = first_form.locator("button[name='status'][value='done']")
            if not task.count():
                task = first_form.locator("button[name='status'][value='minimum']")
            if task.count():
                task.click()
                page.wait_for_load_state("networkidle")
                expect(page.locator(".plan-counter")).to_be_visible()

        # Мобильная ширина и тёмная тема не должны ломать структуру.
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(BASE_URL + "/today")
        page.evaluate(
            "localStorage.setItem('healthycats.theme', 'dark'); "
            "document.documentElement.dataset.theme = 'dark';"
        )
        page.reload()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        assert page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )

        context.close()

        reduced_context = browser.new_context(
            reduced_motion="reduce",
            viewport={"width": 1280, "height": 900},
            locale="ru-RU",
        )
        reduced_page = reduced_context.new_page()
        sign_in(reduced_page)
        reduced_page.goto(BASE_URL + "/today")
        expect(reduced_page.locator(".daily-plan")).to_be_visible()
        expect(reduced_page.locator("html")).to_have_attribute("data-motion", "off")

        reduced_context.close()
        browser.close()

    assert not errors, errors
    print("OK: дневной план, формы отметок, мобильная ширина и reduced motion")


if __name__ == "__main__":
    main()
