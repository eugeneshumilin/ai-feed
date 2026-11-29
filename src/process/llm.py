"""Клиент LLM: OpenRouter (основной) → Groq (запасной).
Оба совместимы с форматом OpenAI Chat Completions, поэтому код один."""

from __future__ import annotations

import json
import logging
import re
import time

import httpx

from src.common import env

log = logging.getLogger("llm")


def _providers() -> list[dict]:
    providers = []
    if env("OPENROUTER_API_KEY"):
        # Можно указать несколько моделей через запятую — пробуются по очереди
        for model in env("OPENROUTER_MODEL", "openrouter/free").split(","):
            if model.strip():
                providers.append({
                    "name": "openrouter",
                    "url": "https://openrouter.ai/api/v1/chat/completions",
                    "key": env("OPENROUTER_API_KEY"),
                    "model": model.strip(),
                })
    if env("GROQ_API_KEY"):
        providers.append({
            "name": "groq",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "key": env("GROQ_API_KEY"),
            "model": env("GROQ_MODEL", "openai/gpt-oss-120b"),
        })
    if not providers:
        raise RuntimeError("Нет ни одного ключа LLM: задайте OPENROUTER_API_KEY или GROQ_API_KEY")
    return providers


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)  # убираем markdown-обёртку
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("в ответе нет JSON")
    return json.loads(text[start:end + 1])


def ask_json(prompt: str, retries: int = 2) -> dict:
    """Отправляет промпт и возвращает разобранный JSON.
    Перебирает провайдеров; у каждого — несколько попыток."""
    errors = []
    for p in _providers():
        for attempt in range(retries + 1):
            try:
                r = httpx.post(
                    p["url"],
                    headers={"Authorization": f"Bearer {p['key']}"},
                    json={
                        "model": p["model"],
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.3,
                    },
                    timeout=180,
                )
                if r.status_code == 429:  # лимит — ждём и пробуем снова
                    wait = int(r.headers.get("retry-after", "20") or 20)
                    log.warning("%s (%s): лимит запросов, жду %dс", p["name"], p["model"], wait)
                    time.sleep(min(wait, 60))
                    continue
                if 400 <= r.status_code < 500:
                    # Ошибка в запросе к этой модели — повтор не поможет (а попытки съедают лимит).
                    # Сразу переходим к следующей модели и пишем причину в лог.
                    msg = f"{p['name']} ({p['model']}): HTTP {r.status_code}: {r.text[:300]}"
                    log.warning(msg)
                    errors.append(msg)
                    break
                r.raise_for_status()
                content = r.json()["choices"][0]["message"]["content"] or ""
                data = _extract_json(content)
                log.info("%s (%s): ответ получен", p["name"], p["model"])
                return data
            except Exception as e:
                errors.append(f"{p['name']}#{attempt + 1}: {e}")
                log.warning("%s (%s): попытка %d не удалась: %s", p["name"], p["model"], attempt + 1, e)
                time.sleep(3)
    raise RuntimeError("Все LLM-провайдеры недоступны:\n" + "\n".join(errors))
