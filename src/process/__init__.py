"""Этап обработки: фильтр → оценка важности → перевод топа."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta

from src.common import Post, clean_text, load_prompt, load_raw_window, processed_path, read_json, write_json
from src.process.assets import localize
from src.process.enrich import enrich
from src.process.llm import ask_json

log = logging.getLogger("process")

RANK_BATCH = 30  # постов в одном запросе на оценку
TRANSLATE_BATCH = 8  # постов в одном запросе на перевод
MIN_SCORE = 6  # порог важности
MAX_ITEMS = 15  # максимум новостей в день
TAGS = {"релиз", "исследование", "мнение", "бизнес", "инструменты", "другое"}


# ---------- 1. Фильтр без LLM ----------

def prefilter(posts: list[Post]) -> list[Post]:
    out = []
    for p in posts:
        if p.is_retweet or p.is_reply:
            continue
        text = re.sub(r"https?://\S+", "", p.text).strip()
        if len(text) < 40 and not p.quoted_text:  # «lol», «🔥», одна ссылка
            continue
        out.append(p)
    log.info("Фильтр: %d → %d", len(posts), len(out))
    return out


def _clean(text: str) -> str:
    return clean_text(text)


def _post_for_llm(i: int, p: Post) -> dict:
    d = {"i": i, "author": f"{p.author_name} (@{p.author_handle})", "text": _clean(p.text)[:1500]}
    if p.article_title:
        d["kind"] = "статья (лонгрид): дан заголовок и первый абзац"
    if p.quoted_text:
        d["quoted"] = (f"{p.quoted_author}: " if p.quoted_author else "") + _clean(p.quoted_text)[:600]
    return d


# ---------- 2. Оценка важности ----------

def rank(posts: list[Post]) -> list[tuple[Post, int]]:
    template = load_prompt("rank")
    scored: list[tuple[Post, int]] = []
    for start in range(0, len(posts), RANK_BATCH):
        batch = posts[start:start + RANK_BATCH]
        payload = [_post_for_llm(i, p) for i, p in enumerate(batch)]
        prompt = template.replace("{posts}", json.dumps(payload, ensure_ascii=False, indent=1))
        try:
            items = ask_json(prompt).get("items", [])
        except Exception as e:
            log.error("Оценка пачки не удалась: %s", e)
            continue
        for it in items:
            try:
                i, score = int(it["i"]), int(it["score"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= i < len(batch) and it.get("dup_of") in (None, "null", i):
                scored.append((batch[i], score))
    scored.sort(key=lambda t: (t[1], t[0].created_at), reverse=True)
    return scored


# ---------- 3. Перевод ----------

def translate(posts: list[Post], scores: dict[str, int] | None = None) -> list[dict]:
    scores = scores or {}
    template = load_prompt("translate")
    result = []
    for start in range(0, len(posts), TRANSLATE_BATCH):
        batch = posts[start:start + TRANSLATE_BATCH]
        payload = [_post_for_llm(i, p) for i, p in enumerate(batch)]
        prompt = template.replace("{posts}", json.dumps(payload, ensure_ascii=False, indent=1))
        try:
            items = {int(it["i"]): it for it in ask_json(prompt).get("items", []) if "i" in it}
        except Exception as e:
            log.error("Перевод пачки не удался: %s", e)
            continue
        for i, p in enumerate(batch):
            it = items.get(i)
            if not it or not str(it.get("translation", "")).strip():
                log.warning("Нет перевода для %s — пропускаю", p.url)
                continue
            tag = str(it.get("tag", "другое")).strip().lower()
            result.append({
                **p.to_dict(),
                "text": _clean(p.text),
                "quoted_text": _clean(p.quoted_text),
                "translation": str(it["translation"]).strip(),
                "context": str(it.get("context", "")).strip(),
                "headline": str(it.get("headline", "")).strip(),
                "tag": tag if tag in TAGS else "другое",
                "score": scores.get(p.id, 0),
            })
    return result


# ---------- Весь этап ----------

def run_process(day: date, hours: int = 24) -> list[dict]:
    posts = prefilter(load_raw_window(hours))
    if not posts:
        log.warning("Нет постов для обработки")
        return []

    # Уже обработанное (сегодня и в прошлые дни) повторно не берём
    path = processed_path(day)
    existing = read_json(path, {"date": day.isoformat(), "items": [], "telegram_sent": False})
    done_ids = {it["id"] for it in existing["items"]}
    seen = set(done_ids)
    for back in range(1, 4):
        seen |= {it["id"] for it in read_json(processed_path(day - timedelta(days=back)), {}).get("items", [])}
    posts = [p for p in posts if p.id not in seen]

    # Полный текст, цитаты, статьи и картинки — из FxTwitter (Nitter отдаёт обрезанное)
    enrich(posts)

    scored = rank(posts)
    top = [p for p, s in scored if s >= MIN_SCORE][: max(0, MAX_ITEMS - len(done_ids))]
    log.info("Отобрано %d из %d (порог %d)", len(top), len(posts), MIN_SCORE)

    items = translate(top, {p.id: s for p, s in scored})
    localize(items)  # аватарки и картинки — к себе на сайт
    existing["items"] += items
    write_json(path, existing)
    log.info("Готово: %d новостей за %s", len(existing["items"]), day)
    return existing["items"]
