"""Preview a single source without database writes, LLM calls or Telegram."""

import argparse
import json

from collector.readers import PUBLISHERS, discover, read_article


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=sorted(PUBLISHERS))
    parser.add_argument("url", help="одна согласованная страница-источник")
    parser.add_argument("--limit", type=int, default=1, choices=range(1, 16))
    args = parser.parse_args()
    try:
        items = discover(args.kind, args.url)
    except Exception as error:
        parser.exit(1, f"Источник недоступен: {error}\n")
    print(f"Найдено ссылок на странице: {len(items)}; проверяем: {min(args.limit, len(items))}")
    failed = 0
    for item in items[:args.limit]:
        try:
            article = read_article(args.kind, item)
            print(json.dumps({
                "url": article["url"], "title": article["title"],
                "published_at": article["published_at"],
                "text_chars": len(article["text"]), "preview": article["text"][:240],
            }, ensure_ascii=False))
        except Exception as error:
            failed += 1
            print(f"Не удалось прочитать {item['url']}: {error}")
    if failed:
        parser.exit(1, f"Ошибок чтения статей: {failed}\n")


if __name__ == "__main__":
    main()
