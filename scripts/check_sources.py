"""Проверка источников: что реально отдают RSS блогов и Nitter-инстансы.

Запуск:
    python scripts/check_sources.py                    # все RSS блогов и Nitter на примере @karpathy
    python scripts/check_sources.py SpaceXSI polynoamial  # конкретные аккаунты X
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import feedparser
import httpx

from src.common import load_sources

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def check(label: str, url: str) -> None:
    try:
        r = httpx.get(url, headers={"User-Agent": UA}, timeout=15, follow_redirects=True)
    except Exception as e:
        print(f"❌ {label}\n   {url}\n   ошибка соединения: {e}\n")
        return
    f = feedparser.parse(r.content)
    ctype = r.headers.get("content-type", "?")
    print(f"{'✅' if f.entries else '⚠️ '} {label}\n   {url}")
    print(f"   HTTP {r.status_code} | {ctype} | {len(r.content)} байт | записей: {len(f.entries)}")
    if f.entries:
        e = f.entries[0]
        print(f"   последняя: {e.get('published', e.get('updated', '—'))} | {e.get('title', '')[:70]}")
    else:
        snippet = r.text[:200].replace("\n", " ")
        print(f"   начало ответа: {snippet}")
    print()


def check_profile(handle: str) -> None:
    url = f"https://api.fxtwitter.com/{handle}"
    try:
        r = httpx.get(url, headers={"User-Agent": UA}, timeout=15)
        user = (r.json() or {}).get("user") or {}
        mark = "✅" if user else "⚠️ "
        print(f"{mark} FxTwitter @{handle}\n   HTTP {r.status_code} | имя: {user.get('name', '—')} | аватар: {user.get('avatar_url', '—')}\n")
    except Exception as e:
        print(f"❌ FxTwitter @{handle}\n   ошибка: {e}\n")


def main() -> None:
    s = load_sources()
    handles = sys.argv[1:]
    if handles:
        for h in handles:
            print(f"===== @{h} =====\n")
            for inst in s["nitter"]:
                check(f"Nitter {inst}", f"{inst.rstrip('/')}/{h}/rss")
            check_profile(h)
        return
    print("===== RSS блогов =====\n")
    for f in s["rss"]:
        check(f["name"], f["url"])
    print("===== Nitter (на примере @karpathy) =====\n")
    for inst in s["nitter"]:
        check(inst, f"{inst.rstrip('/')}/karpathy/rss")


if __name__ == "__main__":
    main()
