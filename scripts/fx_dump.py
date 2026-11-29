"""Сохраняет ответ FxTwitter по твитам в fx_debug/<id>.json — для отладки.

Запуск:  python scripts/fx_dump.py 2126412600816943385 2126898366047297669
"""

import json
import sys
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent.parent / "fx_debug"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"

OUT.mkdir(exist_ok=True)
for tid in sys.argv[1:]:
    try:
        r = httpx.get(f"https://api.fxtwitter.com/status/{tid}", headers={"User-Agent": UA}, timeout=20)
        data = r.json()
    except Exception as e:
        print(f"❌ {tid}: {e}")
        continue
    (OUT / f"{tid}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tw = data.get("tweet") or {}
    print(f"✅ {tid}: HTTP {r.status_code} | длина текста {len(tw.get('text') or '')} | "
          f"статья: {'да' if tw.get('article') else 'нет'} | цитата: {'да' if tw.get('quote') else 'нет'}")
print(f"\nСохранено в {OUT}")
