"""Точка входа.

Примеры:
    python -m src.main collect           # собрать новые посты
    python -m src.main process           # отобрать и перевести за последние 24 часа
    python -m src.main publish --dry-run # собрать сайт, Telegram только показать
    python -m src.main daily             # всё сразу: collect → process → publish
    python -m src.main site              # только пересобрать сайт
"""

from __future__ import annotations

import argparse
import logging
import sys

from src.common import today_msk

log = logging.getLogger("main")


def main() -> int:
    parser = argparse.ArgumentParser(description="AI-лента: сбор, перевод, публикация")
    parser.add_argument("command", choices=["collect", "process", "publish", "daily", "site"])
    parser.add_argument("--dry-run", action="store_true", help="не отправлять в Telegram, только показать")
    parser.add_argument("--hours", type=int, default=24, help="окно постов для обработки, в часах")
    args = parser.parse_args()
    day = today_msk()

    if args.command in ("collect", "daily"):
        from src.collect import run_collect
        run_collect()

    if args.command in ("process", "daily"):
        from src.process import run_process
        run_process(day, hours=args.hours)

    if args.command in ("publish", "daily"):
        from src.publish import run_publish
        run_publish(day, dry_run=args.dry_run)

    if args.command == "site":
        from src.publish.site import build_site
        build_site()

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log.exception("Ошибка: %s", e)
        from src.publish.telegram import notify_admin
        notify_admin(f"❌ ai-feed упал: {e}")
        sys.exit(1)
