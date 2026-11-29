"""Сравнение бесплатных моделей OpenRouter на переводе одного и того же поста.

Запуск:
    python scripts/test_models.py           # список бесплатных моделей + тест 6 крупнейших
    python scripts/test_models.py 10        # протестировать 10 моделей

Каждая модель — один запрос из дневного лимита OpenRouter (50 в день на бесплатных моделях).
Понравившуюся модель (или несколько через запятую) впишите в .env:
    OPENROUTER_MODEL=модель1,модель2
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from src.common import env

SAMPLE = (
    "nobody:\n\nyour agent in prod at 3am: crashes silently.\n\n"
    "Managed Agents are built for that part. In this video, @megaconfidence shows you "
    "how to build one with the Agents SDK and pits a Mistral Large 4 agent against a "
    "critical security flaw.\n\nNow in public preview."
)
PROMPT = (
    "Переведи пост из X на русский язык. Пиши естественно, как русскоязычный техноблогер. "
    "Названия моделей, продуктов и устоявшиеся термины не калькируй, @упоминания оставь как есть. "
    "Ответь только переводом.\n\nПост:\n" + SAMPLE
)


def main() -> None:
    key = env("OPENROUTER_API_KEY")
    if not key:
        sys.exit("Нет OPENROUTER_API_KEY в .env")
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 6

    models = httpx.get("https://openrouter.ai/api/v1/models", timeout=30).json()["data"]
    free = [m for m in models if m["id"].endswith(":free")]
    free.sort(key=lambda m: m.get("context_length") or 0, reverse=True)

    print(f"Бесплатных моделей: {len(free)}\n")
    for m in free:
        print(f"  {m['id']:<55} контекст {m.get('context_length') or '?'}")
    print(f"\n===== Тест перевода на {min(limit, len(free))} моделях =====")

    for m in free[:limit]:
        t = time.time()
        try:
            r = httpx.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={"model": m["id"], "messages": [{"role": "user", "content": PROMPT}], "temperature": 0.3},
                timeout=120,
            )
            r.raise_for_status()
            text = (r.json()["choices"][0]["message"]["content"] or "").strip()
            print(f"\n--- {m['id']} ({time.time() - t:.0f} с)\n{text}")
        except Exception as e:
            print(f"\n--- {m['id']}: ошибка {e}")
        time.sleep(3)


if __name__ == "__main__":
    main()
