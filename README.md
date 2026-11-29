# AI-лента

Каждый день собирает посты ключевых людей и компаний AI-индустрии, отбирает главное,
переводит на русский и публикует на сайте и в Telegram-канале
[@ai_feed_rus](https://t.me/ai_feed_rus).

## Как это работает

```
collect  →  X (twscrape, запасной аккаунт) + Nitter (резерв) + Bluesky + RSS блогов
            → data/raw/ГГГГ-ММ-ДД.json
process  →  фильтр → LLM-оценка важности → LLM-перевод топа
            → data/processed/ГГГГ-ММ-ДД.json
publish  →  сайт в docs/ + дайджест в Telegram
```

Сайт публикуется в GitHub Pages прямо из GitHub Actions; папка `docs/` в git не хранится.
Видео скачиваются при сборке (за последние 14 дней) и живут только на сайте.

LLM: OpenRouter (основной) → Groq (запасной), только бесплатные модели.
Всё запускается по расписанию в GitHub Actions (`.github/workflows/`).

## Локальный запуск

```bash
cd ~/projects/ai-feed
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # и заполнить ключи

python -m src.main collect            # собрать посты
python -m src.main process            # отобрать и перевести
python -m src.main publish --dry-run  # собрать сайт, Telegram только показать
open docs/index.html                  # посмотреть сайт
python scripts/check_sources.py       # проверить, что отдают RSS и Nitter
```

## Настройка

- Источники — `config/accounts.yaml`
- Промпты — `config/prompts/`
- Порог важности и число новостей в день — константы в `src/process/__init__.py`
