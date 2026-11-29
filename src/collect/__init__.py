"""Этап сбора: X (+ запасной Nitter), Bluesky, RSS."""

from __future__ import annotations

import logging

from src.common import env, load_sources, load_state, save_raw_posts, save_state, update_profiles
from src.publish.telegram import notify_admin

log = logging.getLogger("collect")


def run_collect() -> int:
    sources = load_sources()
    state = load_state()
    posts = []
    profiles_seen: dict = {}

    handles = sources["x"]
    x_failed: list[str] = handles
    if handles and not (env("X_USERNAME") and env("X_COOKIES")):
        log.info("Cookie X не заданы — собираю X через Nitter")
    elif handles:
        try:
            from src.collect.x import collect_x
            x_posts, x_failed = collect_x(handles, state)
            posts += x_posts
        except Exception as e:
            log.error("Сбор из X упал целиком: %s", e)
            notify_admin(f"⚠️ Сбор из X не работает: {e}\nПробую Nitter.")

    # Без cookie или если основной путь не справился — добираем через Nitter
    if x_failed and sources["nitter"]:
        from src.collect.feeds import collect_x_via_nitter
        posts += collect_x_via_nitter(x_failed, sources["nitter"], profiles_seen)

    from src.collect.feeds import collect_bluesky, collect_rss
    posts += collect_bluesky(sources["bluesky"])
    posts += collect_rss(sources["rss"])

    added = save_raw_posts(posts)
    update_profiles(posts, profiles_seen)
    from src.process.assets import localize_profiles
    localize_profiles(sources["x"])  # аватарки для списка источников
    save_state(state)
    log.info("Сбор завершён: получено %d, новых %d", len(posts), added)
    return added
