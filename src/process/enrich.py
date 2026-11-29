"""Полный текст постов X через открытый API FxTwitter.

Nitter отдаёт посты не целиком: длинные посты обрезаны до ~280 символов,
от статей (лонгридов) остаётся только начало анонса, а цитата вклеена в текст.
Поэтому для постов, прошедших фильтр, берём данные у FxTwitter:
полный текст, цитату отдельно, статью целиком, картинки и превью видео.
Если FxTwitter недоступен — пост остаётся как есть.
"""

from __future__ import annotations

import logging
import time

import httpx

from src.common import Post

log = logging.getLogger("enrich")

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def fetch_tweet(tweet_id: str) -> dict:
    r = httpx.get(f"https://api.fxtwitter.com/status/{tweet_id}", headers={"User-Agent": UA}, timeout=20)
    r.raise_for_status()
    tweet = r.json().get("tweet")
    if not tweet:
        raise ValueError("пустой ответ")
    return tweet


def _media(tw: dict) -> list[str]:
    """Картинки и превью видео — в том порядке, в каком они в посте."""
    urls = []
    for m in (tw.get("media") or {}).get("all") or []:
        if m.get("type") == "photo" and m.get("url"):
            urls.append(m["url"])
        elif m.get("type") in ("video", "gif") and m.get("thumbnail_url"):
            urls.append(m["thumbnail_url"])
    return urls[:4]


def _author(tw: dict) -> str:
    a = tw.get("author") or {}
    name, handle = a.get("name", ""), a.get("screen_name", "")
    return f"{name} (@{handle})" if handle else name


def _article(art: dict) -> tuple[str, list[dict], str]:
    """(заголовок, блоки текста, ссылка на обложку)"""
    blocks = []
    for b in ((art.get("content") or {}).get("blocks")) or []:
        text = (b.get("text") or "").strip()
        if not text:
            continue
        kind = "h" if str(b.get("type", "")).startswith("header") else "p"
        blocks.append({"type": kind, "text": text})
    if not blocks and art.get("preview_text"):
        blocks = [{"type": "p", "text": art["preview_text"]}]
    cover = (((art.get("cover_media") or {}).get("media_info")) or {}).get("original_img_url", "")
    return art.get("title", ""), blocks, cover


def apply(p: Post, tw: dict) -> None:
    """Переносит данные из ответа FxTwitter в пост."""
    art = tw.get("article")
    if art:
        title, blocks, cover = _article(art)
        p.article_title = title
        p.article_blocks = blocks
        # В тексте статьи-поста — только ссылка на неё; для ленты берём заголовок и первый абзац
        lead = next((b["text"] for b in blocks if b["type"] == "p"), art.get("preview_text", ""))
        p.text = f"{title}\n\n{lead}".strip()
        p.media = [cover] if cover else []
    else:
        if tw.get("text"):
            p.text = tw["text"]
        p.media = _media(tw)

    q = tw.get("quote")
    if q:
        p.quoted_text = q.get("text", "")
        p.quoted_author = _author(q)
        p.quoted_url = q.get("url", "")
        p.quoted_media = _media(q)
    else:
        p.quoted_text, p.quoted_author, p.quoted_url, p.quoted_media = "", "", "", []

    avatar = (tw.get("author") or {}).get("avatar_url")
    if avatar:
        p.author_avatar = avatar.replace("_normal.", "_200x200.")


def enrich(posts: list[Post]) -> None:
    ok = 0
    for p in posts:
        if p.source != "x" or not p.id.startswith("x:"):
            continue
        try:
            apply(p, fetch_tweet(p.id[2:]))
            ok += 1
        except Exception as e:
            log.warning("FxTwitter: %s не обогащён (%s) — оставляю текст из Nitter", p.url, e)
        time.sleep(0.5)  # не торопимся, сервис бесплатный
    log.info("Полный текст из FxTwitter: %d из %d", ok, sum(p.source == "x" for p in posts))
