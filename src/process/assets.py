"""Скачивание аватарок и картинок к себе, чтобы сайт не зависел от серверов X.

Файлы лежат в assets/ (хранятся в репозитории) и при сборке копируются на сайт.
Имя файла содержит хеш исходной ссылки: если автор сменит аватарку,
ссылка поменяется и скачается новая картинка.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from pathlib import Path
from urllib.parse import unquote

import httpx

from src.common import ASSETS_DIR, CACHE_DIR, PROFILES_FILE, load_profiles, write_json

log = logging.getLogger("assets")

MAX_BYTES = 3 * 1024 * 1024  # больше 3 МБ не качаем
EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def _hash(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:10]


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", s)[:40]


def _download(url: str, subdir: str, stem: str) -> str:
    """Скачивает картинку и возвращает путь относительно корня сайта ('' при ошибке)."""
    folder = ASSETS_DIR / subdir
    existing = list(folder.glob(f"{stem}.*")) if folder.exists() else []
    if existing:
        return f"assets/{subdir}/{existing[0].name}"
    try:
        r = httpx.get(url, headers={"User-Agent": UA}, timeout=20, follow_redirects=True)
        r.raise_for_status()
        ctype = r.headers.get("content-type", "").split(";")[0].strip()
        if ctype not in EXT or len(r.content) > MAX_BYTES:
            log.warning("Пропускаю %s (%s, %d байт)", url, ctype, len(r.content))
            return ""
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{stem}.{EXT[ctype]}"
        (folder / name).write_bytes(r.content)
        return f"assets/{subdir}/{name}"
    except Exception as e:
        log.warning("Не удалось скачать %s: %s", url, e)
        return ""


def _from_nitter(url: str) -> str:
    """Nitter отдаёт картинки через себя: https://<инстанс>/pic/<закодированный путь>.
    Достаём из такой ссылки адрес оригинала на pbs.twimg.com."""
    m = re.search(r"/pic/(?:orig/)?(.+)$", url)
    if not m or "twimg" in url.split("/pic/")[0]:
        return url
    path = unquote(m.group(1))
    if path.startswith("http"):
        return path
    return "https://pbs.twimg.com/" + path.lstrip("/")


def _photo_url(url: str) -> str:
    # У X можно запросить уменьшенную версию — экономим место
    if "pbs.twimg.com/media/" in url:
        return re.sub(r"\?.*$", "", url) + "?name=small"
    return url


def localize(items: list[dict]) -> None:
    """Добавляет к новостям avatar_local и media_local (на месте)."""
    for it in items:
        if it.get("author_avatar") and not it.get("avatar_local"):
            stem = f"{_safe(it['author_handle'])}-{_hash(it['author_avatar'])}"
            it["avatar_local"] = _download(_from_nitter(it["author_avatar"]), "avatars", stem)
        if it.get("media") and not it.get("media_local"):
            # Список выровнен с it["media"]: на месте неудачной загрузки — пустая строка
            it["media_local"] = [
                _download(_photo_url(_from_nitter(url)), "media", f"{_hash(it['id'])}-{n}")
                for n, url in enumerate(it["media"])
            ]
        if it.get("quoted_media") and not it.get("quoted_media_local"):
            it["quoted_media_local"] = [
                _download(_photo_url(_from_nitter(url)), "media", f"{_hash(it['id'])}-q{n}")
                for n, url in enumerate(it["quoted_media"])
            ]


def _fx_profile(handle: str) -> dict:
    """Имя и аватарка аккаунта X через открытый API FxTwitter (запасной путь)."""
    r = httpx.get(f"https://api.fxtwitter.com/{handle}", headers={"User-Agent": UA}, timeout=15)
    r.raise_for_status()
    user = r.json().get("user") or {}
    return {"name": user.get("name", ""), "avatar": user.get("avatar_url", "")}


def localize_profiles(handles: list[str] | None = None) -> None:
    """Скачивает аватарки всех известных авторов — для списка источников на сайте.
    Для аккаунтов из handles, о которых ничего не известно, спрашивает FxTwitter."""
    profiles = load_profiles()
    for h in handles or []:
        prof = profiles.get(h.lower(), {})
        if prof.get("avatar"):
            continue
        try:
            info = _fx_profile(h)
        except Exception as e:
            log.warning("Профиль @%s не получен: %s", h, e)
            continue
        if info.get("avatar"):
            prof = profiles.setdefault(h.lower(), {})
            prof["handle"] = h
            prof["avatar"] = info["avatar"].replace("_normal.", "_200x200.")
            if info.get("name"):
                prof["name"] = info["name"]
            log.info("Профиль @%s взят из FxTwitter", h)
    for key, prof in profiles.items():
        avatar = prof.get("avatar")
        if not avatar:
            continue
        stem = f"{_safe(prof.get('handle', key))}-{_hash(avatar)}"
        if not prof.get("avatar_local", "").endswith(tuple(f"{stem}.{e}" for e in EXT.values())):
            path = _download(_from_nitter(avatar), "avatars", stem)
            if path:
                prof["avatar_local"] = path
    write_json(PROFILES_FILE, profiles)


# ---------- Видео ----------

VIDEO_THUMB = re.compile(r"(amplify_video_thumb|ext_tw_video_thumb|tweet_video_thumb)")
VIDEO_MAX_BYTES = 25 * 1024 * 1024  # длиннее не качаем — остаётся превью со ссылкой
VIDEO_TARGET_BITRATE = 1_000_000  # ~480–640p: хватает для ленты и весит немного


def is_video_thumb(url: str) -> bool:
    return bool(VIDEO_THUMB.search(unquote(url or "")))


def _video_urls(tweet_id: str) -> list[str]:
    """Ссылки на mp4 всех видео твита через открытый API FxTwitter."""
    r = httpx.get(f"https://api.fxtwitter.com/status/{tweet_id}",
                  headers={"User-Agent": UA}, timeout=20, follow_redirects=True)
    r.raise_for_status()
    videos = (((r.json().get("tweet") or {}).get("media") or {}).get("videos")) or []
    urls = []
    for v in videos:
        mp4 = [x for x in v.get("variants") or [] if "mp4" in (x.get("content_type") or "") and x.get("url")]
        if mp4:
            # самое качественное из тех, что не тяжелее целевого битрейта; иначе самое лёгкое
            fit = [x for x in mp4 if (x.get("bitrate") or 0) <= VIDEO_TARGET_BITRATE]
            best = max(fit, key=lambda x: x.get("bitrate") or 0) if fit else min(mp4, key=lambda x: x.get("bitrate") or 0)
            urls.append(best["url"])
        elif v.get("url"):
            urls.append(v["url"])
    return urls


def _download_video(url: str, path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    size = 0
    try:
        with httpx.stream("GET", url, headers={"User-Agent": UA}, timeout=60, follow_redirects=True) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(256 * 1024):
                    size += len(chunk)
                    if size > VIDEO_MAX_BYTES:
                        raise ValueError("видео больше лимита")
                    f.write(chunk)
        tmp.replace(path)
        return True
    except Exception as e:
        log.warning("Видео %s не скачано: %s", url, e)
        tmp.unlink(missing_ok=True)
        return False


def fetch_videos(tweet_id: str, count: int) -> list[Path | None]:
    """Возвращает пути к mp4 в кэше (по порядку видео в твите).
    Уже скачанные берёт из кэша без запросов в сеть."""
    folder = CACHE_DIR / "videos"
    paths = [folder / f"{tweet_id}-{k}.mp4" for k in range(count)]
    if all(p.exists() for p in paths):
        return paths
    try:
        urls = _video_urls(tweet_id)
    except Exception as e:
        log.warning("Не удалось узнать видео твита %s: %s", tweet_id, e)
        return [p if p.exists() else None for p in paths]
    result = []
    for k, p in enumerate(paths):
        if p.exists():
            result.append(p)
        elif k < len(urls) and _download_video(urls[k], p):
            result.append(p)
        else:
            result.append(None)
    return result


def cleanup_video_cache(keep_days: int) -> None:
    folder = CACHE_DIR / "videos"
    if not folder.exists():
        return
    limit = time.time() - keep_days * 86400
    for f in folder.glob("*.mp4"):
        if f.stat().st_mtime < limit:
            f.unlink()
