"""Общие вещи: пути, настройки, модель поста, чтение/запись данных."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
STATE_FILE = DATA_DIR / "state.json"
PROFILES_FILE = DATA_DIR / "profiles.json"  # имена и аватарки авторов (для списка источников)
CACHE_DIR = ROOT / ".cache"  # видео и прочее, что не храним в git
SITE_DIR = ROOT / "docs"  # GitHub Pages публикует эту папку
TEMPLATES_DIR = ROOT / "templates"
STATIC_DIR = ROOT / "static"
ASSETS_DIR = ROOT / "assets"  # скачанные аватарки и картинки, копируются на сайт

TZ = ZoneInfo("Europe/Moscow")

load_dotenv(ROOT / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
# twscrape очень разговорчивый — приглушаем
logging.getLogger("httpx").setLevel(logging.WARNING)


def env(name: str, default: str = "") -> str:
    # Пустое значение (например, незаданная переменная в GitHub) считаем отсутствующим
    return os.environ.get(name, "").strip() or default


def load_sources() -> dict:
    with open(CONFIG_DIR / "accounts.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    for key in ("x", "bluesky", "rss", "nitter"):
        data[key] = data.get(key) or []
    # Аккаунты X можно писать списком или группами: {"Компании": [...], ...}
    if isinstance(data["x"], dict):
        data["x_groups"] = {g: list(v or []) for g, v in data["x"].items()}
        data["x"] = [h for v in data["x_groups"].values() for h in v]
    else:
        data["x_groups"] = {"X": list(data["x"])}
    return data


def load_prompt(name: str) -> str:
    return (CONFIG_DIR / "prompts" / f"{name}.md").read_text(encoding="utf-8")


_NITTER_LABELS = re.compile(r"^\s*(Video|Article|GIF|Image|Статья|Видео)\s*$", re.M)


_NITTER_LINK = re.compile(r"^\s*—\s*https?://\S*nitter\S*\s*$", re.M | re.I)


def clean_text(text: str) -> str:
    """Убирает служебные подписи Nitter («Video», «Article»), его ссылки и лишние пустые строки."""
    text = _NITTER_LABELS.sub("", text or "")
    text = _NITTER_LINK.sub("", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def today_msk() -> date:
    return now_utc().astimezone(TZ).date()


@dataclass
class Post:
    id: str  # уникальный id: "x:123", "bsky:...", "rss:..."
    source: str  # x | bluesky | rss
    author_handle: str
    author_name: str
    text: str
    url: str
    created_at: str  # ISO 8601, UTC
    media: list[str] = field(default_factory=list)  # ссылки на картинки в оригинале
    author_avatar: str = ""  # ссылка на аватарку в оригинале
    is_reply: bool = False
    is_retweet: bool = False
    quoted_text: str = ""
    quoted_author: str = ""  # «Имя (@логин)» автора цитаты
    quoted_url: str = ""
    quoted_media: list[str] = field(default_factory=list)
    article_title: str = ""  # для статей X (лонгридов)
    article_blocks: list[dict] = field(default_factory=list)  # [{"type": "h"|"p", "text": ...}]

    @property
    def created(self) -> datetime:
        return datetime.fromisoformat(self.created_at)

    @property
    def local_date(self) -> date:
        return self.created.astimezone(TZ).date()

    @classmethod
    def from_dict(cls, d: dict) -> "Post":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------- JSON-хранилище ----------

def read_json(path: Path, default):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def raw_path(d: date) -> Path:
    return RAW_DIR / f"{d.isoformat()}.json"


def processed_path(d: date) -> Path:
    return PROCESSED_DIR / f"{d.isoformat()}.json"


def save_raw_posts(posts: list[Post]) -> int:
    """Раскладывает посты по файлам дней (по московской дате), без дублей.
    Возвращает число реально новых постов."""
    by_day: dict[date, list[Post]] = {}
    for p in posts:
        by_day.setdefault(p.local_date, []).append(p)

    added = 0
    for d, day_posts in by_day.items():
        path = raw_path(d)
        existing = read_json(path, [])
        seen = {p["id"] for p in existing}
        for p in day_posts:
            if p.id not in seen:
                existing.append(p.to_dict())
                seen.add(p.id)
                added += 1
        existing.sort(key=lambda p: p["created_at"])
        write_json(path, existing)
    return added


def load_raw_window(hours: int = 24, until: datetime | None = None) -> list[Post]:
    """Все собранные посты за последние `hours` часов."""
    until = until or now_utc()
    since = until - timedelta(hours=hours)
    first, last = since.astimezone(TZ).date(), until.astimezone(TZ).date()
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    posts = []
    for d in days:
        for raw in read_json(raw_path(d), []):
            p = Post.from_dict(raw)
            if since <= p.created <= until:
                posts.append(p)
    return posts


def load_profiles() -> dict:
    """{handle_в_нижнем_регистре: {"handle", "name", "avatar", "avatar_local"}}"""
    return read_json(PROFILES_FILE, {})


def update_profiles(posts: list["Post"], extra: dict | None = None) -> None:
    """Обновляет имена и аватарки авторов: из постов и из шапок лент (extra)."""
    profiles = load_profiles()
    for handle, info in (extra or {}).items():
        prof = profiles.setdefault(handle.lower(), {})
        prof["handle"] = handle
        if info.get("name"):
            prof["name"] = info["name"]
        if info.get("avatar"):
            prof["avatar"] = info["avatar"]
    for p in posts:
        if p.source != "x":
            continue
        prof = profiles.setdefault(p.author_handle.lower(), {})
        prof["handle"] = p.author_handle
        if p.author_name:
            prof["name"] = p.author_name
        if p.author_avatar:
            prof["avatar"] = p.author_avatar
    write_json(PROFILES_FILE, profiles)


def load_state() -> dict:
    state = read_json(STATE_FILE, {})
    state.setdefault("x_user_ids", {})
    state.setdefault("x_last_seen", {})
    return state


def save_state(state: dict) -> None:
    write_json(STATE_FILE, state)
