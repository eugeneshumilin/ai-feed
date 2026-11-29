"""Сбор постов из X через twscrape и запасной аккаунт (по cookie)."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import timedelta, timezone

from src.common import DATA_DIR, Post, env, now_utc

log = logging.getLogger("collect.x")

PER_ACCOUNT_LIMIT = 20  # сколько последних постов смотреть у каждого аккаунта
MAX_AGE = timedelta(days=2)  # старее не берём (важно при первом запуске)


def _to_post(tw) -> Post:
    user = tw.user
    rt = getattr(tw, "retweetedTweet", None)
    quoted = getattr(tw, "quotedTweet", None)
    reply_to = getattr(tw, "inReplyToUser", None)
    # Ответ самому себе — это продолжение треда, его не считаем «реплаем»
    is_reply = bool(getattr(tw, "inReplyToTweetId", None)) and not (
        reply_to is not None and getattr(reply_to, "username", "").lower() == user.username.lower()
    )
    media = []
    if getattr(tw, "media", None):
        media = [ph.url for ph in (tw.media.photos or [])][:4]
    avatar = (getattr(user, "profileImageUrl", "") or "").replace("_normal.", "_200x200.")
    return Post(
        id=f"x:{tw.id_str}",
        source="x",
        author_handle=user.username,
        author_name=user.displayname or user.username,
        text=tw.rawContent or "",
        url=tw.url or f"https://x.com/{user.username}/status/{tw.id_str}",
        created_at=tw.date.astimezone(timezone.utc).isoformat(),
        media=media,
        author_avatar=avatar,
        is_reply=is_reply,
        is_retweet=rt is not None,
        quoted_text=(quoted.rawContent if quoted is not None else "") or "",
    )


async def _collect(handles: list[str], state: dict) -> tuple[list[Post], list[str]]:
    from twscrape import API  # импорт здесь, чтобы остальной код работал и без twscrape

    username = env("X_USERNAME")
    cookies = env("X_COOKIES")
    if not username or not cookies:
        raise RuntimeError("Не заданы X_USERNAME / X_COOKIES в .env")

    api = API(str(DATA_DIR / "x_accounts.db"))
    # Пароль и почта не нужны при входе по cookie — подставляем заглушки
    await api.pool.add_account(username, "-", "-@example.com", "-", cookies=cookies)

    ids: dict = state["x_user_ids"]
    last_seen: dict = state["x_last_seen"]
    cutoff = now_utc() - MAX_AGE
    posts: list[Post] = []
    failed: list[str] = []

    for handle in handles:
        try:
            uid = ids.get(handle)
            if not uid:
                user = await api.user_by_login(handle)
                if user is None:
                    log.warning("@%s: аккаунт не найден", handle)
                    failed.append(handle)
                    continue
                uid = ids[handle] = user.id

            newest = int(last_seen.get(handle, 0))
            got = 0
            async for tw in api.user_tweets(int(uid), limit=PER_ACCOUNT_LIMIT):
                if tw.user.id != int(uid):
                    continue  # чужой пост в ленте (бывает у закрепов/ретвитов)
                if tw.id <= int(last_seen.get(handle, 0)) or tw.date < cutoff:
                    continue
                posts.append(_to_post(tw))
                newest = max(newest, tw.id)
                got += 1
            last_seen[handle] = str(newest)
            log.info("@%s: новых постов %d", handle, got)
        except Exception as e:  # один сломанный аккаунт не должен ронять весь сбор
            log.warning("@%s: ошибка %s", handle, e)
            failed.append(handle)
        # пауза между аккаунтами, чтобы не выглядеть как бот
        await asyncio.sleep(random.uniform(2, 5))

    return posts, failed


def collect_x(handles: list[str], state: dict) -> tuple[list[Post], list[str]]:
    """Возвращает (посты, аккаунты_с_ошибкой)."""
    return asyncio.run(_collect(handles, state))
