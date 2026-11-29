"""Этап публикации: сайт + Telegram."""

from __future__ import annotations

from datetime import date

from src.common import processed_path, read_json, write_json
from src.publish.site import build_site, day_url
from src.publish.telegram import post_digest


def run_publish(day: date, dry_run: bool = False) -> None:
    build_site()
    path = processed_path(day)
    data = read_json(path, None)
    if not data or data.get("telegram_sent"):
        return  # нечего публиковать или уже опубликовано
    if post_digest(data["date"], data["items"], day_url(data["date"]), dry_run=dry_run):
        data["telegram_sent"] = True
        write_json(path, data)
