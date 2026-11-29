"""Публикация дайджеста в Telegram-канал и уведомления админу."""

from __future__ import annotations

import html
import logging
import re

import httpx

from src.common import env

log = logging.getLogger("telegram")

LIMIT = 4000  # у Telegram 4096 символов на сообщение — берём с запасом
TAG_EMOJI = {
    "релиз": "🚀", "исследование": "🔬", "мнение": "💬",
    "бизнес": "💼", "инструменты": "🛠", "другое": "📌",
}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]


def _send(chat_id: str, text: str) -> None:
    token = env("TELEGRAM_BOT_TOKEN")
    if not token or not chat_id:
        log.info("Telegram не настроен — сообщение не отправлено")
        return
    r = httpx.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        },
        timeout=30,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Telegram ответил {r.status_code}: {r.text}")


def notify_admin(text: str) -> None:
    try:
        _send(env("TELEGRAM_ADMIN_CHAT_ID"), html.escape(text))
    except Exception as e:
        log.warning("Не удалось уведомить админа: %s", e)


def _short(s: str, n: int) -> str:
    s = s.strip()
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def _headline(it: dict) -> str:
    """Заголовок от LLM; для старых новостей без него — начало перевода."""
    h = (it.get("headline") or "").strip().strip("«»\"").rstrip(".")
    return h or f"{it['author_name']}: {_short(re.sub(r'\s+', ' ', it['translation']), 110)}"


def build_digest(day_iso: str, items: list[dict], day_url: str) -> list[str]:
    """Дайджест-заголовки: одна строка на новость со ссылкой на оригинал.
    Подробности и переводы — на сайте. Если не влезает в одно сообщение, режем на несколько."""
    y, m, d = (int(x) for x in day_iso.split("-"))
    header = f"<b>🤖 AI-новости за {d} {MONTHS[m - 1]}</b>\n"
    footer = f'\n<a href="{day_url}">Все новости дня с переводами →</a>'

    lines = []
    for it in sorted(items, key=lambda x: x.get("score", 0), reverse=True):
        emoji = TAG_EMOJI.get(it.get("tag"), "📌")
        lines.append(
            f"{emoji} {html.escape(_headline(it))} — "
            f'<a href="{html.escape(it["url"])}">оригинал</a>'
        )

    messages, cur = [], header
    for line in lines:
        if len(cur) + len(line) + len(footer) + 2 > LIMIT:
            messages.append(cur)
            cur = ""
        cur += "\n" + line + "\n"
    cur += footer
    messages.append(cur)
    return messages


def post_digest(day_iso: str, items: list[dict], day_url: str, dry_run: bool = False) -> bool:
    if not items:
        log.info("Нечего публиковать в Telegram")
        return False
    messages = build_digest(day_iso, items, day_url)
    if dry_run:
        print("\n----- Telegram (dry-run) -----\n" + "\n=====\n".join(messages))
        return False
    for msg in messages:
        _send(env("TELEGRAM_CHANNEL"), msg)
    log.info("Опубликовано в Telegram: %d сообщ.", len(messages))
    return True
