# test_llm_example.py — живая проверка выбранного LLM API (СР6, Задача 1).
# Ключ ВСЕГДА читается из переменной окружения LLM_API_KEY (или из ../src/.env) — никогда не коммить ключ в Git!
#
# Запуск на сервере Yandex Cloud (GigaChat с сертификатом Минцифры РФ — рекомендуемый способ):
#   LLM_API_KEY=ВАШ_КЛЮЧ LLM_CA_BUNDLE=../src/certs/russian_trusted_root_ca.pem python test_llm_example.py
#
# Быстрый тест GigaChat без установки сертификата (только для первичной проверки):
#   LLM_API_KEY=ВАШ_КЛЮЧ LLM_VERIFY_SSL=0 python test_llm_example.py
#
# Проверка резервного OpenRouter:
#   LLM_API_KEY=ВАШ_КЛЮЧ LLM_BASE_URL=https://openrouter.ai/api/v1 LLM_MODEL=nvidia/nemotron-3.5-lightning:free python test_llm_example.py
#
# Зависимости: requests>=2.32.0 (опционально python-dotenv>=1.0.1)

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

import requests

try:
    from dotenv import load_dotenv

    _src_env = Path(__file__).resolve().parent.parent / "src" / ".env"
    if _src_env.is_file():
        load_dotenv(_src_env)
except ImportError:
    pass

REQUIRED_PLAN_KEYS = (
    "name",
    "type",
    "trigger",
    "action",
    "period",
    "goal",
    "minimum",
    "days",
    "replacement_plan",
)


def get_ssl_verify():
    """Возвращает параметр verify для requests с учётом сертификата НУЦ Минцифры РФ."""
    verify_flag = os.environ.get("LLM_VERIFY_SSL", "1").strip().lower()
    if verify_flag in ("0", "false", "no"):
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        return False

    ca_bundle = os.environ.get("LLM_CA_BUNDLE", "").strip()
    if ca_bundle:
        ca_path = Path(ca_bundle)
        if not ca_path.is_absolute():
            src_candidate = Path(__file__).resolve().parent.parent / "src" / ca_path
            if src_candidate.is_file():
                return str(src_candidate)
        if ca_path.is_file():
            return str(ca_path)

    # Автопоиск локального сертификата Минцифры в src/certs/
    repo_cert = Path(__file__).resolve().parent.parent / "src" / "certs" / "russian_trusted_root_ca.pem"
    if repo_cert.is_file():
        return str(repo_cert)

    return True


def build_completions_url(base_url: str) -> str:
    clean = base_url.strip().rstrip("/")
    if clean.endswith("/chat/completions"):
        return clean
    return f"{clean}/chat/completions"


def extract_json_object(raw_text: str) -> dict:
    """Извлекает и валидирует JSON-объект из ответа модели (включая Markdown-обёртку)."""
    text = (raw_text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Ожидался JSON-объект (словарь), получен другой тип")
    return data


def validate_plan_contract(plan: dict) -> list[str]:
    """Проверяет соответствие JSON-ответа 9-польному контракту проекта «Бережно»."""
    errors = []
    for key in REQUIRED_PLAN_KEYS:
        if key not in plan:
            errors.append(f"отсутствует ключ '{key}'")
    if plan.get("type") not in ("useful", "replacement"):
        errors.append(f"некорректный type: {plan.get('type')!r}")
    if plan.get("period") not in ("morning", "day", "evening"):
        errors.append(f"некорректный period: {plan.get('period')!r}")
    days = plan.get("days")
    if not isinstance(days, list) or not days or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
        errors.append(f"days должен быть непустым списком целых чисел 0..6, получено: {days!r}")
    return errors


def call_llm(messages: list[dict]) -> tuple[str, float]:
    """Отправляет запрос в chat/completions и возвращает (ответ, время в секундах)."""
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "Переменная окружения LLM_API_KEY не задана. "
            "Задайте её в src/.env или запустите: LLM_API_KEY=ВАШ_КЛЮЧ python test_llm_example.py"
        )

    base_url = os.environ.get("LLM_BASE_URL", "https://api.giga.chat/v1").strip()
    model = os.environ.get("LLM_MODEL", "GigaChat-2").strip()
    verify = get_ssl_verify()
    headers = {"Content-Type": "application/json"}

    # GigaChat: двухшаговый OAuth-токен (ngw.devices.sberbank.ru:9443).
    # OpenRouter и остальные OpenAI-совместимые провайдеры принимают ключ напрямую в Bearer.
    if "giga.chat" in base_url.lower() or "devices.sberbank.ru" in base_url.lower():
        auth_url = os.environ.get("LLM_AUTH_URL", "https://ngw.devices.sberbank.ru:9443/api/v2/oauth").strip()
        scope = (
            os.environ.get("LLM_SCOPE")
            or os.environ.get("LLM_GIGACHAT_SCOPE")
            or "GIGACHAT_API_PERS"
        ).strip()
        token_resp = requests.post(
            auth_url,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "RqUID": str(uuid.uuid4()),
                "Authorization": f"Basic {api_key}",
            },
            data={"scope": scope},
            timeout=15,
            verify=verify,
        )
        token_resp.raise_for_status()
        access_token = token_resp.json()["access_token"]
        headers["Authorization"] = f"Bearer {access_token}"
    else:
        headers["Authorization"] = f"Bearer {api_key}"

    completions_url = build_completions_url(base_url)
    t0 = time.time()
    resp = requests.post(
        completions_url,
        headers=headers,
        json={"model": model, "messages": messages, "temperature": 0.4},
        timeout=30,
        verify=verify,
    )
    elapsed = time.time() - t0
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"], elapsed


def main() -> int:
    # 1) Генерация плана привычки — строго валидный JSON по 9-польному контракту проекта.
    plan_messages = [
        {
            "role": "system",
            "content": (
                "Ты помощник бережного трекера привычек. Верни ТОЛЬКО валидный JSON без пояснений "
                "и без Markdown с ключами: name (строка до 60 символов), type ('useful' или 'replacement'), "
                "trigger (строка), action (строка), period ('morning', 'day' или 'evening'), "
                "goal (строка), minimum (строка), days (массив целых чисел 0..6, где 0 — понедельник), "
                "replacement_plan (строка, пустая для useful). Все значения на русском языке."
            ),
        },
        {
            "role": "user",
            "content": "Хочу читать 20 минут каждый вечер перед сном.",
        },
    ]

    try:
        habit_content, habit_dt = call_llm(plan_messages)
    except Exception as exc:
        print(f"[Ошибка запроса плана] {exc}", file=sys.stderr)
        return 1

    print(f"[Привычка/JSON] {habit_dt:.2f} с\n{habit_content}\n")
    try:
        parsed_plan = extract_json_object(habit_content)
        contract_errors = validate_plan_contract(parsed_plan)
        if contract_errors:
            print(f"[Валидация контракта] Предупреждения: {', '.join(contract_errors)}\n")
        else:
            print("[Валидация контракта] OK — валидный JSON, все 9 полей соответствуют контракту.\n")
    except Exception as exc:
        print(f"[Валидация JSON] Ошибка парсинга: {exc}\n", file=sys.stderr)

    # 2) Разбор пропуска на экране «Поддержка» — короткий бережный текст без чувства вины.
    support_messages = [
        {
            "role": "system",
            "content": (
                "Ты бережный помощник трекера привычек. Пиши на русском языке на «ты», "
                "без чувства вины, без морализаторства, без HTML и Markdown, не длиннее 350 символов."
            ),
        },
        {
            "role": "user",
            "content": "Сегодня я пропустил привычку читать перед сном, потому что не было сил. Поддержи меня и предложи мягкий шаг.",
        },
    ]

    try:
        support_content, support_dt = call_llm(support_messages)
    except Exception as exc:
        print(f"[Ошибка запроса поддержки] {exc}", file=sys.stderr)
        return 1

    print(f"[Поддержка/текст] {support_dt:.2f} с\n{support_content}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
