"""Сбор из RSS: блоги, Bluesky и запасные Nitter-инстансы."""

from __future__ import annotations

import html
import logging
import re
import time
from calendar import timegm
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import feedparser
import httpx

from src.common import Post, now_utc

log = logging.getLogger("collect.feeds")

MAX_AGE = timedelta(days=2)
PAUSE = 1.5  # секунд между аккаунтами в Nitter
RATE_LIMIT_WAIT = 15  # сколько ждать после ответа «слишком много запросов»
UA = "Mozilla/5.0 (compatible; ai-feed/1.0; +https://github.com/eugeneshumilin/ai-feed)"


def _strip_html(s: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", s or "", flags=re.I)
    s = re.sub(r"</p>\s*<p>", "\n\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _entry_time(e) -> datetime | None:
    t = e.get("published_parsed") or e.get("updated_parsed")
    if not t:
        return None
    return datetime.fromtimestamp(timegm(t), tz=timezone.utc)


def _fetch(url: str, timeout: float = 20):
    r = httpx.get(url, headers={"User-Agent": UA}, timeout=timeout, follow_redirects=True)
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    if feed.bozo and not feed.entries:
        raise ValueError(f"не похоже на RSS: {feed.bozo_exception}")
    return feed


def collect_rss(feeds: list[dict]) -> list[Post]:
    cutoff = now_utc() - MAX_AGE
    posts = []
    for f in feeds:
        try:
            feed = _fetch(f["url"])
        except Exception as e:
            log.warning("RSS %s: %s", f["name"], e)
            continue
        n = 0
        for e in feed.entries:
            ts = _entry_time(e)
            if not ts or ts < cutoff:
                continue
            title = _strip_html(e.get("title", ""))
            summary = _strip_html(e.get("summary", ""))[:600]
            posts.append(Post(
                id=f"rss:{e.get('id') or e.get('link')}",
                source="rss",
                author_handle=f["name"],
                author_name=f["name"],
                text=f"{title}\n\n{summary}".strip(),
                url=e.get("link", ""),
                created_at=ts.isoformat(),
            ))
            n += 1
        log.info("RSS %s: постов %d", f["name"], n)
    return posts


def collect_bluesky(handles: list[str]) -> list[Post]:
    cutoff = now_utc() - MAX_AGE
    posts = []
    for h in handles:
        try:
            feed = _fetch(f"https://bsky.app/profile/{h}/rss")
        except Exception as e:
            log.warning("Bluesky %s: %s", h, e)
            continue
        name = _strip_html(feed.feed.get("title", h)) or h
        for e in feed.entries:
            ts = _entry_time(e)
            if not ts or ts < cutoff:
                continue
            posts.append(Post(
                id=f"bsky:{e.get('id') or e.get('link')}",
                source="bluesky",
                author_handle=h,
                author_name=name,
                text=_strip_html(e.get("summary", "")),
                url=e.get("link", ""),
                created_at=ts.isoformat(),
            ))
    return posts


def collect_x_via_nitter(handles: list[str], instances: list[str],
                         profiles_out: dict | None = None) -> list[Post]:
    """Запасной путь для X. Пробует инстансы по очереди для каждого аккаунта.
    В profiles_out складывает имя и аватарку автора — даже если новых постов нет."""
    cutoff = now_utc() - MAX_AGE
    posts = []
    alive = list(instances)
    fails = {inst: 0 for inst in instances}  # ошибок подряд у каждого инстанса
    for h in handles:
        if not alive:
            log.warning("nitter: живых инстансов не осталось")
            break
        time.sleep(PAUSE)  # пауза между аккаунтами, чтобы Nitter не ограничивал нас (HTTP 429)
        for inst in list(alive):
            url = f"{inst.rstrip('/')}/{h}/rss"
            try:
                try:
                    feed = _fetch(url, timeout=10)
                except httpx.HTTPStatusError as e:
                    if e.response.status_code != 429:
                        raise
                    log.info("nitter %s: слишком много запросов, жду %dс", inst, RATE_LIMIT_WAIT)
                    time.sleep(RATE_LIMIT_WAIT)
                    feed = _fetch(url, timeout=10)
                fails[inst] = 0
            except Exception as e:
                log.debug("nitter %s @%s: %s", inst, h, e)
                fails[inst] += 1
                if fails[inst] >= 3:  # три ошибки подряд — считаем мёртвым
                    log.warning("nitter: %s не отвечает, отключаю", inst)
                    alive.remove(inst)
                continue
            avatar = urljoin(inst + "/", (feed.feed.get("image") or {}).get("href", "")) if (feed.feed.get("image") or {}).get("href") else ""
            name = _strip_html(feed.feed.get("title", "")).split(" / ")[0].strip()
            if profiles_out is not None and (name or avatar):
                profiles_out[h] = {"name": name, "avatar": avatar}
            for e in feed.entries:
                ts = _entry_time(e)
                m = re.search(r"/status/(\d+)", e.get("link", ""))
                if not ts or ts < cutoff or not m:
                    continue
                title = e.get("title", "")
                posts.append(Post(
                    id=f"x:{m.group(1)}",
                    source="x",
                    author_handle=h,
                    author_name=_strip_html(feed.feed.get("title", h)).split(" / ")[0] or h,
                    text=_strip_html(e.get("summary", "")) or title,
                    url=f"https://x.com/{h}/status/{m.group(1)}",
                    created_at=ts.isoformat(),
                    media=[urljoin(inst + "/", u) for u in re.findall(r'<img[^>]+src="([^"]+)"', e.get("summary", ""))][:4],
                    author_avatar=avatar,
                    is_reply=title.startswith("R to @"),
                    is_retweet=title.startswith("RT by @"),
                ))
            break  # этот инстанс сработал — к следующему аккаунту
        else:
            log.warning("nitter: @%s не удалось получить ни с одного инстанса", h)
    return posts
