"""Генерация статического сайта в папку docs/.

docs/ не хранится в git: GitHub Actions собирает сайт и публикует его в GitHub Pages.
"""

from __future__ import annotations

import logging
import shutil
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from urllib.parse import urlparse
from xml.sax.saxutils import escape

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.common import (ASSETS_DIR, PROCESSED_DIR, SITE_DIR, STATIC_DIR, TEMPLATES_DIR, TZ,
                        clean_text, env, load_profiles, load_sources, read_json, today_msk)
from src.process.assets import cleanup_video_cache, fetch_videos, is_video_thumb
from src.publish.telegram import MONTHS, TAG_EMOJI

log = logging.getLogger("site")

INDEX_DAYS = 7  # сколько дней показывать на главной
VIDEO_DAYS = 14  # за сколько дней хранить видео на сайте; у старых — превью со ссылкой
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
COLORS = ["#e57373", "#64b5f6", "#81c784", "#ffb74d", "#ba68c8", "#4db6ac", "#f06292", "#7986cb"]


def _human_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}, {WEEKDAYS[d.weekday()]}"


def _avatar_color(handle: str) -> str:
    return COLORS[sum(map(ord, handle)) % len(COLORS)]


MONTHS_SHORT = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]


def _when(iso: str) -> str:
    """«27 ноя, 23:27 МСК» — дата и время поста по Москве."""
    t = datetime.fromisoformat(iso).astimezone(TZ)
    return f"{t.day} {MONTHS_SHORT[t.month - 1]}, {t:%H:%M} МСК"


def _when_full(iso: str) -> str:
    """Подсказка при наведении: полная дата по Москве и по UTC."""
    t = datetime.fromisoformat(iso)
    m = t.astimezone(TZ)
    u = t.astimezone(timezone.utc)
    return f"{m.day} {MONTHS[m.month - 1]} {m.year}, {m:%H:%M} по Москве ({u:%H:%M} UTC)"


# ---------- Данные ----------

def _media_items(it: dict, prefix: str = "") -> list[dict]:
    """Картинки и видео поста (или цитаты, prefix="quoted_") в удобном для шаблона виде."""
    originals = it.get(f"{prefix}media") or []
    local = it.get(f"{prefix}media_local") or []
    if len(local) != len(originals):  # старый формат данных — без выравнивания
        return [{"src": p, "video": False} for p in local if p]
    return [{"src": p, "video": is_video_thumb(u)} for p, u in zip(local, originals) if p]


def _load_days() -> list[dict]:
    days = []
    for path in sorted(PROCESSED_DIR.glob("*.json"), reverse=True):
        data = read_json(path, {})
        items = sorted(data.get("items", []), key=lambda x: x.get("score", 0), reverse=True)
        for it in items:
            it["media_items"] = _media_items(it)
            it["quoted_media_items"] = _media_items(it, "quoted_")
            it["text"] = clean_text(it.get("text", ""))
            it["quoted_text"] = clean_text(it.get("quoted_text", ""))
        if items:
            days.append({"date": data["date"], "human": _human_date(data["date"]), "items": items})
    return days


def _attach_videos(days: list[dict]) -> int:
    """Скачивает (или берёт из кэша) видео свежих постов и кладёт их на сайт."""
    since = today_msk() - timedelta(days=VIDEO_DAYS)
    count = 0
    for day in days:
        if date.fromisoformat(day["date"]) < since:
            continue
        for it in day["items"]:
            vids = [m for m in it["media_items"] if m["video"]]
            if not vids or not it["id"].startswith("x:"):
                continue
            tweet_id = it["id"][2:]
            for m, path in zip(vids, fetch_videos(tweet_id, len(vids))):
                if path:
                    dest = SITE_DIR / "assets" / "videos" / path.name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, dest)
                    m["video_src"] = f"assets/videos/{path.name}"
                    count += 1
    cleanup_video_cache(VIDEO_DAYS + 3)
    return count


def _sources() -> list[dict]:
    """Список источников для левой колонки, по группам."""
    src = load_sources()
    profiles = load_profiles()
    groups = []
    for title, handles in src["x_groups"].items():
        items = []
        for h in handles:
            prof = profiles.get(h.lower(), {})
            items.append({
                "key": f"x:{h.lower()}",
                "name": prof.get("name") or h,
                "sub": f"@{prof.get('handle') or h}",
                "handle": h,
                "avatar_local": prof.get("avatar_local", ""),
                "url": f"https://x.com/{h}",
            })
        groups.append({"title": title, "items": items})
    if src["bluesky"]:
        groups.append({"title": "Bluesky", "items": [
            {"key": f"bluesky:{h.lower()}", "name": h, "sub": "Bluesky", "handle": h, "avatar_local": "", "url": f"https://bsky.app/profile/{h}"}
            for h in src["bluesky"]
        ]})
    if src["rss"]:
        blogs = []
        for f in src["rss"]:
            u = urlparse(f["url"])
            blogs.append({"key": f"rss:{f['name'].lower()}", "name": f["name"], "sub": u.netloc.removeprefix("www."), "handle": f["name"],
                          "avatar_local": "", "url": f.get("site") or f"{u.scheme}://{u.netloc}"})
        groups.append({"title": "Блоги", "items": blogs})
    return groups


def _rss(days: list[dict], site_url: str, title: str) -> str:
    entries = []
    for day in days[:INDEX_DAYS]:
        for it in day["items"]:
            pub = format_datetime(datetime.fromisoformat(it["created_at"]))
            desc = escape(f"{it['text']}\n\n— Перевод —\n{it['translation']}")
            entries.append(
                f"<item><title>{escape(it['author_name'])}: {escape(it['translation'][:90])}</title>"
                f"<link>{escape(it['url'])}</link><guid isPermaLink=\"false\">{escape(it['id'])}</guid>"
                f"<pubDate>{pub}</pubDate><description>{desc}</description></item>"
            )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
        f"<title>{escape(title)}</title><link>{escape(site_url)}/</link>"
        "<description>Главные AI-новости из соцсетей с переводом на русский</description>"
        f"<language>ru</language>{''.join(entries)}</channel></rss>"
    )


# ---------- Сборка ----------

def build_site() -> None:
    site_url = env("SITE_URL", "").rstrip("/")
    title = env("SITE_TITLE", "AI-лента")
    jenv = Environment(loader=FileSystemLoader(TEMPLATES_DIR), autoescape=select_autoescape())
    jenv.filters["avatar_color"] = _avatar_color
    jenv.filters["when"] = _when
    jenv.filters["when_full"] = _when_full

    days = _load_days()
    sources = _sources()
    common = {
        "site_title": title,
        "tag_emoji": TAG_EMOJI,
        "telegram": env("TELEGRAM_CHANNEL").lstrip("@"),
        "sources": sources,
        "sources_count": sum(len(g["items"]) for g in sources),
    }

    # Пересобираем docs/ с нуля, чтобы не оставалось устаревших файлов
    if SITE_DIR.exists():
        shutil.rmtree(SITE_DIR)
    (SITE_DIR / "days").mkdir(parents=True)
    shutil.copytree(STATIC_DIR, SITE_DIR / "static")
    if ASSETS_DIR.exists():
        shutil.copytree(ASSETS_DIR, SITE_DIR / "assets")
    (SITE_DIR / ".nojekyll").touch()  # GitHub Pages: отдавать файлы как есть

    videos = _attach_videos(days)

    def render(tpl: str, out: str, root: str, **ctx) -> None:
        html = jenv.get_template(tpl).render(**common, root=root, **ctx)
        (SITE_DIR / out).write_text(html, encoding="utf-8")

    render("index.html", "index.html", ".", days=days[:INDEX_DAYS], has_more=len(days) > INDEX_DAYS)
    render("archive.html", "archive.html", ".", days=days)
    for day in days:
        render("day.html", f"days/{day['date']}.html", "..", day=day)
    (SITE_DIR / "feed.xml").write_text(_rss(days, site_url, title), encoding="utf-8")

    log.info("Сайт собран: %d дней, видео %d → %s", len(days), videos, SITE_DIR)


def day_url(day_iso: str) -> str:
    return f"{env('SITE_URL', '').rstrip('/')}/days/{day_iso}.html"
