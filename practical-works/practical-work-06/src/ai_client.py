"""
Модуль подключения к внешним языковым моделям (LLM API) для сервиса «бережно».
Поддерживает:
- Основной провайдер: GigaChat API (Сбер) — OAuth 2.0 с кэшированием токена и SSL Минцифры.
- Резервный провайдер: OpenRouter (и любые OpenAI-совместимые API) — прямой Bearer-ключ.
- Локальный fallback без падений, если ключ не задан или API недоступен.

Реализует:
- ФТ-1.5: ИИ-генерация плана привычки (POST /api/ai/generate-plan)
- ФТ-5.3: Бережный разбор пропуска (POST /api/ai/analyze-miss)
- ФТ-5.4: Интеграция с внешней LLM по API + безопасный fallback
"""

from collections import Counter
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import threading
import time
import uuid

from flask import g, jsonify, request

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

try:
    import requests
except ImportError:
    requests = None

try:
    import urllib3
except ImportError:
    urllib3 = None

try:
    from auth import get_current_user
except ImportError:
    get_current_user = None


# ---------------------------------------------------------------------------
# 1. Константы и загрузка промптов / справочников из data/
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

ALLOWED_TYPES = ("useful", "replacement")
ALLOWED_PERIODS = ("morning", "day", "evening")

DEFAULT_GIGACHAT_BASE_URL = "https://api.giga.chat/v1"
DEFAULT_GIGACHAT_AUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
DEFAULT_GIGACHAT_MODEL = "GigaChat-2"
DEFAULT_GIGACHAT_SCOPE = "GIGACHAT_API_PERS"

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3.5-lightning:free"

# Потокобезопасный кэш OAuth-токена GigaChat (обновляется за 5 минут до истечения)
_GIGACHAT_TOKEN_LOCK = threading.Lock()
_GIGACHAT_TOKEN_CACHE = {
    "cache_key": None,
    "token": None,
    "expires_at": 0.0,
}

DEFAULT_REASON_LABELS = {
    "time": "Не хватило времени",
    "forgot": "Забыл(а)",
    "energy": "Не было сил",
    "plans": "Изменились планы",
    "hard": "Слишком сложно",
    "other": "Другая причина",
}

DEFAULT_FALLBACK_ADVICE = {
    "time": (
        "День оказался плотнее, чем планировалось — так бывает. "
        "Попробуй на ближайшие пару дней оставить только облегчённый минимум "
        "или перенести привычку на более спокойное время суток."
    ),
    "forgot": (
        "В потоке дел легко забыть о новом действии. "
        "Привяжи привычку к уже устойчивому якорю по формуле «После ... я ...» "
        "и оставь простую визуальную подсказку на видном месте."
    ),
    "energy": (
        "Когда нет сил, важнее позаботиться о себе, чем давить на результат. "
        "Завтра засчитай самый короткий минимум на 1–2 минуты — этого хватит, "
        "чтобы мягко сохранить ритм."
    ),
    "plans": (
        "Планы меняются, и расписание может подстраиваться под жизнь. "
        "Если впереди несколько загруженных дней, включи режим «Пауза» — "
        "серия и прогресс останутся в сохранности."
    ),
    "hard": (
        "Если шаг кажется слишком тяжёлым, его можно спокойно уменьшить. "
        "Попробуй на эту неделю снизить обычный объём вдвое или временно "
        "опираться только на минимум."
    ),
    "other": (
        "Один пропуск не отменяет всё, что ты уже сделал(а). "
        "Просто вернись завтра с самого маленького шага — важна не идеальность, "
        "а бережное продолжение."
    ),
}

DEFAULT_PROMPTS = {
    "generate_habit_plan": {
        "system_prompt": (
            "Ты — бережный помощник сервиса привычек «бережно». "
            "Отвечай только на русском. Верни ТОЛЬКО валидный JSON без пояснений и без markdown. "
            "Поля: name (до 60 символов), type (useful или replacement), trigger, action, "
            "period (morning, day или evening), goal, minimum, days (массив чисел 0..6), "
            "replacement_plan (пустая строка для useful)."
        ),
        "user_template": "Пожелание пользователя: {user_goal}",
    },
    "analyze_miss": {
        "system_prompt": (
            "Ты — бережный помощник сервиса привычек «бережно». Поддержи человека после пропуска "
            "без стыда и нравоучений. Отвечай на русском, на «ты», до 450 символов, "
            "без HTML, без списков и без звёздочек."
        ),
        "user_template": (
            "Привычка: {habit_name}. Обычный шаг: {goal}, минимум: {minimum}. "
            "Причина сегодня: {selected_reason}. За 14 дней: выполнено {done_count}, "
            "минимумов {minimum_count}, пропусков {miss_count}. Частые причины: {top_reasons}."
        ),
    },
}


def _load_json_file(filename: str) -> dict | list | None:
    """Безопасно читает JSON-файл из папки data/ в кодировке UTF-8."""
    path = DATA_DIR / filename
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, json.JSONDecodeError):
        return None


def _render_template(template: str, variables: dict[str, str | int]) -> str:
    """Подставляет {переменные} в шаблон, не ломаясь на фигурных скобках JSON."""
    rendered = template
    for key, value in variables.items():
        rendered = rendered.replace(f"{{{key}}}", str(value))
    return rendered


def load_prompt_pair(task_key: str) -> dict[str, str]:
    """Читает system_prompt и user_template для task_key из data/ai_prompts.json."""
    fallback = DEFAULT_PROMPTS[task_key]
    data = _load_json_file("ai_prompts.json")
    if not isinstance(data, dict):
        return dict(fallback)

    section = data.get(task_key)
    if not isinstance(section, dict):
        return dict(fallback)

    sys_prompt = section.get("system_prompt") or section.get("system")
    usr_template = section.get("user_template") or section.get("user")

    return {
        "system_prompt": sys_prompt.strip() if isinstance(sys_prompt, str) and sys_prompt.strip() else fallback["system_prompt"],
        "user_template": usr_template.strip() if isinstance(usr_template, str) and usr_template.strip() else fallback["user_template"],
    }


def load_miss_reasons() -> dict[str, dict[str, str]]:
    """Загружает справочник причин пропуска и fallback-советов из data/miss_reasons.json."""
    reasons = {
        code: {
            "label": DEFAULT_REASON_LABELS[code],
            "fallback_advice": DEFAULT_FALLBACK_ADVICE[code],
        }
        for code in DEFAULT_REASON_LABELS
    }

    raw = _load_json_file("miss_reasons.json")
    items = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        for key, value in raw.items():
            if isinstance(value, dict):
                entry = dict(value)
                entry.setdefault("id", key)
                items.append(entry)

    for item in items:
        if not isinstance(item, dict):
            continue
        code = item.get("id") or item.get("code")
        if not isinstance(code, str) or not code.strip():
            continue
        code = code.strip()
        label = item.get("label") or item.get("title") or reasons.get(code, {}).get("label", code)
        advice = item.get("fallback_advice") or reasons.get(code, {}).get("fallback_advice", DEFAULT_FALLBACK_ADVICE["other"])
        reasons[code] = {
            "label": str(label).strip(),
            "fallback_advice": str(advice).strip(),
        }

    return reasons


def get_fallback_miss_advice(reason_id: str) -> str:
    """Возвращает запасной поддерживающий совет из data/miss_reasons.json."""
    reasons = load_miss_reasons()
    entry = reasons.get(reason_id) or reasons.get("other")
    return entry["fallback_advice"] if entry else DEFAULT_FALLBACK_ADVICE["other"]


# ---------------------------------------------------------------------------
# 2. Конфигурация и универсальный клиент (GigaChat OAuth + OpenRouter)
# ---------------------------------------------------------------------------

def _parse_timeout(raw_value: str, default: int = 15) -> int:
    try:
        return max(3, min(60, int((raw_value or "").strip())))
    except ValueError:
        return default


def _build_chat_url(base_url: str) -> str:
    """Приводит адрес вида .../v1 и .../v1/chat/completions к единому URL."""
    clean = (base_url or "").strip().rstrip("/")
    if not clean:
        return f"{DEFAULT_GIGACHAT_BASE_URL}/chat/completions"
    if clean.endswith("/chat/completions"):
        return clean
    return f"{clean}/chat/completions"


def _detect_provider(base_url: str, model: str, explicit_provider: str = "") -> str:
    """Определяет тип подключения: 'gigachat' (OAuth) или 'openai' (Bearer)."""
    explicit = (explicit_provider or "").strip().lower()
    if explicit in ("gigachat", "sber"):
        return "gigachat"
    if explicit in ("openrouter", "openai", "mistral", "groq", "gemini"):
        return "openai"

    lower_url = (base_url or "").lower()
    lower_model = (model or "").lower()
    if "giga.chat" in lower_url or "sberbank.ru" in lower_url or lower_model.startswith("gigachat"):
        return "gigachat"
    return "openai"


def _resolve_ssl_verify(ca_bundle: str, verify_flag: str) -> bool | str:
    """
    Возвращает параметр verify для requests:
    - путь к файлу сертификата Минцифры (LLM_CA_BUNDLE), если указан и существует;
    - False, если явно задано LLM_VERIFY_SSL=0;
    - True по умолчанию.
    """
    bundle = (ca_bundle or "").strip()
    if bundle:
        path = Path(bundle)
        if not path.is_absolute():
            path = BASE_DIR / path
        if path.exists():
            return str(path)

    if (verify_flag or "1").strip().lower() in ("0", "false", "no", "off"):
        if urllib3 is not None:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        return False

    return True


def get_llm_config() -> dict:
    """Читает параметры основного LLM API из переменных окружения (.env)."""
    base_url = os.environ.get("LLM_BASE_URL", DEFAULT_GIGACHAT_BASE_URL).strip()
    explicit_provider = os.environ.get("LLM_PROVIDER", "").strip()
    raw_model = os.environ.get("LLM_MODEL", "").strip()

    provider = _detect_provider(base_url, raw_model, explicit_provider)
    default_model = DEFAULT_GIGACHAT_MODEL if provider == "gigachat" else DEFAULT_OPENROUTER_MODEL

    return {
        "provider": provider,
        "api_key": os.environ.get("LLM_API_KEY", "").strip(),
        "base_url": base_url,
        "chat_url": _build_chat_url(base_url),
        "model": raw_model or default_model,
        "auth_url": os.environ.get("LLM_AUTH_URL", DEFAULT_GIGACHAT_AUTH_URL).strip(),
        "scope": os.environ.get("LLM_SCOPE", DEFAULT_GIGACHAT_SCOPE).strip(),
        "timeout": _parse_timeout(os.environ.get("LLM_TIMEOUT", "15")),
        "verify": _resolve_ssl_verify(
            os.environ.get("LLM_CA_BUNDLE", ""),
            os.environ.get("LLM_VERIFY_SSL", "1"),
        ),
    }


def get_fallback_llm_config() -> dict | None:
    """
    Читает параметры резервного LLM API (например, OpenRouter),
    если в .env задан FALLBACK_LLM_API_KEY.
    """
    api_key = os.environ.get("FALLBACK_LLM_API_KEY", "").strip()
    if not api_key:
        return None

    base_url = os.environ.get("FALLBACK_LLM_BASE_URL", DEFAULT_OPENROUTER_BASE_URL).strip()
    raw_model = os.environ.get("FALLBACK_LLM_MODEL", DEFAULT_OPENROUTER_MODEL).strip()
    provider = _detect_provider(
        base_url,
        raw_model,
        os.environ.get("FALLBACK_LLM_PROVIDER", ""),
    )

    return {
        "provider": provider,
        "api_key": api_key,
        "base_url": base_url,
        "chat_url": _build_chat_url(base_url),
        "model": raw_model or DEFAULT_OPENROUTER_MODEL,
        "auth_url": os.environ.get("FALLBACK_LLM_AUTH_URL", DEFAULT_GIGACHAT_AUTH_URL).strip(),
        "scope": os.environ.get("FALLBACK_LLM_SCOPE", DEFAULT_GIGACHAT_SCOPE).strip(),
        "timeout": _parse_timeout(os.environ.get("FALLBACK_LLM_TIMEOUT", os.environ.get("LLM_TIMEOUT", "15"))),
        "verify": _resolve_ssl_verify(
            os.environ.get("FALLBACK_LLM_CA_BUNDLE", ""),
            os.environ.get("FALLBACK_LLM_VERIFY_SSL", "1"),
        ),
    }


def _get_gigachat_token(cfg: dict, force_refresh: bool = False) -> dict:
    """
    Получает и кэширует OAuth access_token для GigaChat API.
    Токен живёт 30 минут; обновляется автоматически за 5 минут до истечения.
    """
    cache_key = (cfg["api_key"], cfg["auth_url"], cfg["scope"])
    now = time.time()

    with _GIGACHAT_TOKEN_LOCK:
        if (
            not force_refresh
            and _GIGACHAT_TOKEN_CACHE["cache_key"] == cache_key
            and _GIGACHAT_TOKEN_CACHE["token"]
            and now < _GIGACHAT_TOKEN_CACHE["expires_at"]
        ):
            return {"ok": True, "token": _GIGACHAT_TOKEN_CACHE["token"], "error": None}

        raw_key = cfg["api_key"]
        auth_header = raw_key if raw_key.lower().startswith("basic ") else f"Basic {raw_key}"
        headers = {
            "Authorization": auth_header,
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }

        try:
            response = requests.post(
                cfg["auth_url"],
                headers=headers,
                data={"scope": cfg["scope"]},
                timeout=cfg["timeout"],
                verify=cfg["verify"],
            )
            response.raise_for_status()
            data = response.json()
            token = data.get("access_token")
            if not isinstance(token, str) or not token.strip():
                return {"ok": False, "token": None, "error": "GigaChat OAuth не вернул access_token."}

            # expires_at у Сбера обычно приходит в миллисекундах Unix-времени
            raw_exp = data.get("expires_at")
            if isinstance(raw_exp, (int, float)) and raw_exp > 0:
                exp_sec = raw_exp / 1000.0 if raw_exp > 1e11 else float(raw_exp)
                safe_exp = max(now + 60.0, exp_sec - 300.0)
            else:
                safe_exp = now + 25 * 60

            _GIGACHAT_TOKEN_CACHE["cache_key"] = cache_key
            _GIGACHAT_TOKEN_CACHE["token"] = token.strip()
            _GIGACHAT_TOKEN_CACHE["expires_at"] = safe_exp
            return {"ok": True, "token": token.strip(), "error": None}
        except requests.Timeout:
            return {"ok": False, "token": None, "error": "Превышено время ожидания GigaChat OAuth."}
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            return {"ok": False, "token": None, "error": f"GigaChat OAuth вернул HTTP {status}."}
        except requests.RequestException as exc:
            return {"ok": False, "token": None, "error": f"Ошибка сети при авторизации GigaChat: {exc}"}
        except (TypeError, ValueError):
            return {"ok": False, "token": None, "error": "Некорректный JSON от GigaChat OAuth."}


def _call_provider(
    cfg: dict,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
) -> dict:
    """Выполняет один запрос к выбранному провайдеру (GigaChat или OpenAI-совместимому)."""
    if not cfg["api_key"]:
        return {"ok": False, "text": None, "error": "Не задан LLM_API_KEY в файле .env."}

    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }

    attempts = 2 if cfg["provider"] == "gigachat" else 1
    for attempt in range(attempts):
        if cfg["provider"] == "gigachat":
            token_res = _get_gigachat_token(cfg, force_refresh=(attempt > 0))
            if not token_res["ok"]:
                return {"ok": False, "text": None, "error": token_res["error"]}
            bearer = token_res["token"]
        else:
            raw_key = cfg["api_key"]
            bearer = raw_key[7:].strip() if raw_key.lower().startswith("bearer ") else raw_key

        headers = {
            "Authorization": f"Bearer {bearer}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if "openrouter.ai" in cfg["chat_url"].lower():
            headers["X-Title"] = "Berezhno Habit Tracker"

        try:
            response = requests.post(
                cfg["chat_url"],
                headers=headers,
                json=payload,
                timeout=cfg["timeout"],
                verify=cfg["verify"],
            )
            # Если токен GigaChat истёк раньше срока — сбрасываем кэш и повторяем 1 раз
            if response.status_code == 401 and cfg["provider"] == "gigachat" and attempt == 0:
                continue

            response.raise_for_status()
            data = response.json()
            text = data["choices"][0]["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                return {"ok": False, "text": None, "error": "Модель вернула пустой ответ."}
            return {"ok": True, "text": text.strip(), "error": None}
        except requests.Timeout:
            return {"ok": False, "text": None, "error": "Превышено время ожидания ответа ИИ."}
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            return {"ok": False, "text": None, "error": f"Провайдер ИИ вернул HTTP {status}."}
        except requests.RequestException as exc:
            return {"ok": False, "text": None, "error": f"Ошибка сети при запросе к ИИ: {exc}"}
        except (KeyError, IndexError, TypeError, ValueError):
            return {"ok": False, "text": None, "error": "Неожиданный формат ответа от провайдера ИИ."}

    return {"ok": False, "text": None, "error": "Не удалось выполнить запрос к провайдеру ИИ."}


def call_llm(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.4,
    max_tokens: int = 500,
) -> dict:
    """
    Отправляет запрос в основной API (GigaChat или OpenRouter).
    Если основной API недоступен и в .env задан FALLBACK_LLM_API_KEY,
    автоматически пробует резервный API (например, OpenRouter).
    Никогда не выбрасывает необработанных исключений.
    """
    if requests is None:
        return {
            "ok": False,
            "text": None,
            "error": "Библиотека requests не установлена (pip install requests).",
        }

    primary_cfg = get_llm_config()
    primary_res = _call_provider(primary_cfg, system_prompt, user_prompt, temperature, max_tokens)
    if primary_res["ok"]:
        return primary_res

    fallback_cfg = get_fallback_llm_config()
    if fallback_cfg is not None:
        fallback_res = _call_provider(fallback_cfg, system_prompt, user_prompt, temperature, max_tokens)
        if fallback_res["ok"]:
            return fallback_res
        return {
            "ok": False,
            "text": None,
            "error": f"Основной API: {primary_res['error']}; резервный API: {fallback_res['error']}",
        }

    return primary_res


# ---------------------------------------------------------------------------
# 3. Генерация плана привычки + очистка и нормализация JSON (ФТ-1.5)
# ---------------------------------------------------------------------------

def _extract_json_block(raw_text: str) -> dict | None:
    """Извлекает JSON-объект даже если модель добавила ```json ... ``` или пояснения."""
    cleaned = (raw_text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None

    try:
        parsed = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return None

    return parsed if isinstance(parsed, dict) else None


def _normalize_days(raw_days) -> list[int]:
    """Приводит дни недели к единому контракту [0..6] без дубликатов (минимум 1 день)."""
    if not isinstance(raw_days, list):
        return [0, 1, 2, 3, 4, 5, 6]

    ints = [d for d in raw_days if isinstance(d, int) and not isinstance(d, bool)]
    if ints and 0 not in ints and max(ints) == 7 and min(ints) >= 1:
        ints = [d - 1 for d in ints]

    valid_days = sorted({d for d in ints if 0 <= d <= 6})
    return valid_days if valid_days else [0, 1, 2, 3, 4, 5, 6]


def _normalize_habit_plan(raw_data: dict, user_goal: str) -> dict:
    """Приводит ответ нейросети к точному контракту полей habit_form.html и ai_prompts.json."""
    def _clean_str(key: str, default: str, max_len: int = 100) -> str:
        val = raw_data.get(key)
        if not isinstance(val, str) or not val.strip():
            return default
        clean = re.sub(r"<[^>]+>", "", val)
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean[:max_len] or default

    habit_type = raw_data.get("type")
    if habit_type not in ALLOWED_TYPES:
        habit_type = "useful"

    period = raw_data.get("period")
    if period not in ALLOWED_PERIODS:
        period = "day"

    short_goal = re.sub(r"\s+", " ", user_goal).strip()[:60] or "Новая привычка"
    replacement_plan = (
        _clean_str("replacement_plan", "Сделать 5 спокойных вдохов и переключиться на 2 минуты", 160)
        if habit_type == "replacement"
        else ""
    )

    return {
        "name": _clean_str("name", short_goal, 60),
        "type": habit_type,
        "trigger": _clean_str("trigger", "утреннего чая", 80),
        "action": _clean_str("action", "сделаю небольшой шаг к цели", 100),
        "period": period,
        "goal": _clean_str("goal", "10 минут в спокойном темпе", 80),
        "minimum": _clean_str("minimum", "2 минуты (облегчённый шаг)", 80),
        "days": _normalize_days(raw_data.get("days")),
        "replacement_plan": replacement_plan,
    }


def _build_fallback_plan(user_goal: str) -> dict:
    """Собирает бережный стартовый план локально, если API недоступен."""
    clean_goal = re.sub(r"<[^>]+>", "", (user_goal or ""))
    clean_goal = re.sub(r"\s+", " ", clean_goal).strip()
    lower_goal = clean_goal.lower()

    is_replacement = any(
        word in lower_goal
        for word in ("бросить", "перестать", "меньше", "отказаться", "сладк", "телефон", "скролл", "сигарет")
    )

    if any(word in lower_goal for word in ("утр", "подъём", "завтрак")):
        period = "morning"
    elif any(word in lower_goal for word in ("вечер", "сном", "ноч")):
        period = "evening"
    else:
        period = "day"

    return {
        "name": (clean_goal[:57] + "...") if len(clean_goal) > 60 else (clean_goal or "Маленький шаг к цели"),
        "type": "replacement" if is_replacement else "useful",
        "trigger": "появления привычного импульса" if is_replacement else "утреннего чая или кофе",
        "action": "сделаю короткую паузу и переключусь" if is_replacement else "уделю этому 5–10 минут",
        "period": period,
        "goal": "10 минут спокойно и без спешки",
        "minimum": "2 минуты (достаточно, чтобы сохранить ритм)",
        "days": [0, 1, 2, 3, 4, 5, 6],
        "replacement_plan": (
            "Выпить стакан воды и отложить отвлекающий триггер на 5 минут"
            if is_replacement
            else ""
        ),
    }


def generate_habit_plan(user_goal: str, llm_caller=None) -> dict:
    """Генерирует структуру привычки по описанию пользователя (ФТ-1.5)."""
    clean_goal = re.sub(r"\s+", " ", (user_goal or "")).strip()
    if len(clean_goal) < 3:
        return {
            "ok": False,
            "source": "validation",
            "plan": None,
            "error": "Опиши свою цель чуть подробнее (хотя бы 3 символа).",
        }
    clean_goal = clean_goal[:300]

    prompt_pair = load_prompt_pair("generate_habit_plan")
    system_prompt = prompt_pair["system_prompt"]
    user_prompt = _render_template(prompt_pair["user_template"], {"user_goal": clean_goal})

    caller = llm_caller or call_llm
    llm_result = caller(system_prompt, user_prompt, temperature=0.3, max_tokens=450)
    if llm_result["ok"]:
        parsed = _extract_json_block(llm_result["text"])
        if parsed is not None:
            return {
                "ok": True,
                "source": "ai",
                "plan": _normalize_habit_plan(parsed, clean_goal),
                "error": None,
            }

    return {
        "ok": True,
        "source": "fallback",
        "plan": _build_fallback_plan(clean_goal),
        "error": llm_result.get("error") or "ИИ вернул некорректный формат, подставлен базовый план.",
    }


# ---------------------------------------------------------------------------
# 4. Бережный разбор пропуска (ФТ-5.3) + контекст + Flask-маршруты
# ---------------------------------------------------------------------------

def _sanitize_advice(raw_text: str) -> str:
    """Удаляет <script>, HTML-теги, Markdown-разметку и маркеры списков."""
    text = re.sub(r"<script[^>]*>.*?</script>", "", raw_text or "", flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"(?m)^\s*[-•*]\s+", "", text)
    text = re.sub(r"[*_`#]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _format_top_reasons(raw_top_reasons, reasons_map: dict[str, dict[str, str]]) -> str:
    """Форматирует частые причины пропусков в компактную строку для {top_reasons}."""
    if isinstance(raw_top_reasons, str) and raw_top_reasons.strip():
        return raw_top_reasons.strip()

    if not isinstance(raw_top_reasons, list) or not raw_top_reasons:
        return "пока не повторялись"

    parts = []
    for item in raw_top_reasons[:3]:
        if isinstance(item, dict):
            raw_code = str(item.get("reason") or item.get("id") or "").strip()
            if not raw_code:
                continue
            label = reasons_map[raw_code]["label"] if raw_code in reasons_map else raw_code
            count = item.get("count")
            parts.append(f"{label} ({count})" if count is not None else label)
        elif isinstance(item, str) and item.strip():
            raw_code = item.strip()
            label = reasons_map[raw_code]["label"] if raw_code in reasons_map else raw_code
            parts.append(label)

    return ", ".join(parts) if parts else "пока не повторялись"


def _build_miss_context_from_db(habit_id: int, user_id: int) -> dict:
    """
    Собирает контекст за последние 14 дней из database.py.
    Использует algorithms.miss_support.prepare_ai_miss_context(habit, habit_logs).
    """
    import database

    habit = database.get_habit_by_id(int(habit_id), user_id)
    if not habit:
        return {}

    all_logs = database.get_user_logs(user_id)
    cutoff = (date.today() - timedelta(days=13)).isoformat()
    habit_logs = [
        lg for lg in all_logs
        if lg.get("habit_id") == habit["id"] and str(lg.get("log_date", "")) >= cutoff
    ]

    try:
        from algorithms import miss_support
        if hasattr(miss_support, "prepare_ai_miss_context"):
            return miss_support.prepare_ai_miss_context(habit, habit_logs)
    except Exception:
        pass

    misses = [
        lg for lg in habit_logs
        if lg.get("status") in ("skipped", "missed", "relapse")
    ]
    done_count = sum(1 for lg in habit_logs if lg.get("status") == "done")
    minimum_count = sum(1 for lg in habit_logs if lg.get("status") == "minimum")
    reason_counter = Counter(
        (lg.get("reason") or lg.get("miss_reason"))
        for lg in misses
        if (lg.get("reason") or lg.get("miss_reason"))
    )
    top_reasons = [
        {"reason": code, "count": count}
        for code, count in reason_counter.most_common(3)
    ]

    return {
        "habit_name": habit.get("name", ""),
        "goal": habit.get("goal", ""),
        "minimum": habit.get("minimum", ""),
        "done_count": done_count,
        "minimum_count": minimum_count,
        "miss_count": len(misses),
        "top_reasons": top_reasons,
    }


def analyze_miss(
    reason_id: str,
    context: dict | None = None,
    user_comment: str = "",
    llm_caller=None,
) -> dict:
    """Формирует бережный разбор пропуска (ФТ-5.3) по шаблону data/ai_prompts.json."""
    reasons_map = load_miss_reasons()
    clean_reason = reason_id if reason_id in reasons_map else "other"
    selected_reason = reasons_map[clean_reason]["label"]

    ctx = context or {}
    variables = {
        "habit_name": ctx.get("habit_name") or ctx.get("name") or ctx.get("habit_title") or "выбранная привычка",
        "goal": ctx.get("goal") or ctx.get("regular_step") or "обычный шаг",
        "minimum": ctx.get("minimum") or ctx.get("minimum_step") or "облегчённый минимум",
        "selected_reason": selected_reason,
        "done_count": ctx.get("done_count", ctx.get("done_last_14_days", 0)),
        "minimum_count": ctx.get("minimum_count", ctx.get("minimum_last_14_days", 0)),
        "miss_count": ctx.get("miss_count", ctx.get("misses_last_14_days", 0)),
        "top_reasons": _format_top_reasons(ctx.get("top_reasons"), reasons_map),
    }

    prompt_pair = load_prompt_pair("analyze_miss")
    system_prompt = prompt_pair["system_prompt"]
    user_prompt = _render_template(prompt_pair["user_template"], variables)

    clean_comment = re.sub(r"\s+", " ", (user_comment or "")).strip()[:250]
    if clean_comment:
        user_prompt = f"{user_prompt} Комментарий пользователя: {clean_comment}"

    caller = llm_caller or call_llm
    llm_result = caller(system_prompt, user_prompt, temperature=0.5, max_tokens=300)
    if llm_result["ok"]:
        clean_advice = _sanitize_advice(llm_result["text"])
        if clean_advice:
            return {
                "ok": True,
                "source": "ai",
                "advice": clean_advice,
                "error": None,
            }

    return {
        "ok": True,
        "source": "fallback",
        "advice": get_fallback_miss_advice(clean_reason),
        "error": llm_result.get("error"),
    }


def init_ai_routes(app, require_auth: bool = True):
    """
    Регистрирует JSON-маршруты /api/ai/generate-plan и /api/ai/analyze-miss.
    Подключается в app.py одной строкой: init_ai_routes(app)
    """

    def _get_auth_user():
        if not require_auth:
            return None, None
        user = getattr(g, "user", None)
        if user is None and get_current_user is not None:
            user = get_current_user()
        if user is None:
            return None, (jsonify({"ok": False, "error": "Нужно войти в аккаунт."}), 401)
        return user, None

    @app.post("/api/ai/generate-plan")
    def api_ai_generate_plan():
        _, auth_error = _get_auth_user()
        if auth_error is not None:
            return auth_error

        payload = request.get_json(silent=True) or {}
        user_goal = payload.get("prompt") or payload.get("goal") or ""
        result = generate_habit_plan(user_goal)
        return jsonify(result), (200 if result["ok"] else 400)

    @app.post("/api/ai/analyze-miss")
    def api_ai_analyze_miss():
        user, auth_error = _get_auth_user()
        if auth_error is not None:
            return auth_error

        payload = request.get_json(silent=True) or {}
        reason_id = payload.get("reason") or payload.get("reason_id") or "other"
        user_comment = payload.get("comment", "")
        context = payload.get("context") if isinstance(payload.get("context"), dict) else {}

        habit_id = payload.get("habit_id")
        if habit_id and user is not None:
            try:
                db_context = _build_miss_context_from_db(int(habit_id), user["id"])
                if db_context:
                    context = db_context
            except Exception:
                pass

        result = analyze_miss(reason_id, context=context, user_comment=user_comment)
        return jsonify(result), 200


# ---------------------------------------------------------------------------
# 5. Автономная самопроверка (python ai_client.py)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Проверка нормализации URL и автоопределения провайдера
    assert _build_chat_url("https://api.giga.chat/v1") == "https://api.giga.chat/v1/chat/completions"
    assert _build_chat_url("https://api.giga.chat/v1/") == "https://api.giga.chat/v1/chat/completions"
    assert _build_chat_url("https://openrouter.ai/api/v1/chat/completions") == "https://openrouter.ai/api/v1/chat/completions"
    assert _detect_provider("https://api.giga.chat/v1", "GigaChat-2") == "gigachat"
    assert _detect_provider("https://openrouter.ai/api/v1", "nvidia/nemotron-3.5-lightning:free") == "openai"

    captured_prompts = {}

    def _mock_llm_plan(system_prompt, user_prompt, **kwargs):
        captured_prompts["plan_user"] = user_prompt
        return {
            "ok": True,
            "text": (
                "Вот план:\n```json\n"
                '{"name": "Читать перед сном", "type": "useful", '
                '"trigger": "вечернего душа", "action": "прочитаю 10 страниц", '
                '"period": "evening", "goal": "10 страниц", '
                '"minimum": "1 страница", "days": [0, 1, 2, 3, 4], '
                '"replacement_plan": ""}\n```'
            ),
            "error": None,
        }

    plan_res = generate_habit_plan("Хочу читать книги перед сном", llm_caller=_mock_llm_plan)
    assert plan_res["ok"] is True and plan_res["source"] == "ai"
    assert "{user_goal}" not in captured_prompts["plan_user"]
    assert plan_res["plan"]["days"] == [0, 1, 2, 3, 4]
    assert _normalize_days([1, 2, 3, 4, 5, 6, 7]) == [0, 1, 2, 3, 4, 5, 6]

    def _mock_llm_miss(system_prompt, user_prompt, **kwargs):
        captured_prompts["miss_user"] = user_prompt
        return {
            "ok": True,
            "text": "<b>Бывает, день был плотный.</b> <script>alert(1)</script> Попробуй завтра **1 страницу**.",
            "error": None,
        }

    sample_ctx = {
        "habit_name": "Чтение перед сном",
        "goal": "10 страниц",
        "minimum": "1 страница",
        "done_count": 6,
        "minimum_count": 3,
        "miss_count": 2,
        "top_reasons": [{"reason": "Не хватило времени", "count": 2}],
    }
    miss_res = analyze_miss("energy", context=sample_ctx, llm_caller=_mock_llm_miss)
    assert miss_res["source"] == "ai"
    assert "{" not in captured_prompts["miss_user"], f"Остались нераскрытые плейсхолдеры: {captured_prompts['miss_user']}"
    assert "alert(1)" not in miss_res["advice"] and "**" not in miss_res["advice"]

    def _mock_llm_down(system_prompt, user_prompt, **kwargs):
        return {"ok": False, "text": None, "error": "Timeout"}

    fb_plan = generate_habit_plan("Хочу меньше есть сладкого вечером", llm_caller=_mock_llm_down)
    assert fb_plan["ok"] is True and fb_plan["source"] == "fallback"
    assert fb_plan["plan"]["type"] == "replacement" and fb_plan["plan"]["period"] == "evening"

    fb_miss = analyze_miss("time", context=sample_ctx, llm_caller=_mock_llm_down)
    assert fb_miss["ok"] is True and fb_miss["source"] == "fallback"
    assert len(fb_miss["advice"]) > 20

    print("Все локальные проверки ai_client.py успешно пройдены!")
