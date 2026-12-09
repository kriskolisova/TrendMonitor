"""Read one listing per publisher, then the public text of its articles.

No pagination, category crawling, login or PDF downloads. HTTP errors are
reported to the collector; a blocked page is never treated as an empty feed.
"""

import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

MAX_TEXT = 8000
MAX_RESPONSE = 5_000_000
MIN_TEXT = 120
PUBLISHERS = {"markswebb", "finextra", "pymnts", "trendhunter", "springwise"}
FEEDS = {
    "finextra": "https://www.finextra.com/rss/channel.aspx?channel=mobile",
    "trendhunter": "https://www.trendhunter.com/rss",
}


def fetch(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": "TrendMoni/0.2", "Accept": "text/html,application/rss+xml,application/xml"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        if response.headers.get_content_type() not in (
            "text/html", "application/xhtml+xml", "application/rss+xml",
            "application/atom+xml", "application/xml", "text/xml",
        ):
            raise ValueError("ожидался HTML или RSS, а не файл для скачивания")
        data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE:
            raise ValueError("страница превышает лимит загрузки")
        return data


def clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def canonical_url(href, base):
    parts = urlsplit(urljoin(base, href))
    origin = urlsplit(base)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
        return None
    if parts.hostname.removeprefix("www.") != origin.hostname.removeprefix("www."):
        return None
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.startswith("utm_") and k not in ("fbclid", "gclid")]
    return urlunsplit(("https", origin.netloc, parts.path, urlencode(query), ""))


def parse_date(value):
    if not isinstance(value, str) or not value:
        return None
    value = clean_text(value)
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            moment = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.isoformat()


def parse_listing(kind, url, data):
    soup = BeautifulSoup(data, "html.parser")
    if kind == "markswebb":
        anchors = soup.select("a.b-article[href]")
    elif kind == "pymnts":
        anchors = soup.select(".pymnts-trendscapes-card__title a[href]")
    elif kind == "springwise":
        anchors = [a for a in soup.select("a[href][title]") if a.find(["h3", "h4"])]
    else:
        anchors = soup.select("a[href]")

    result, seen = [], set()
    for anchor in anchors:
        link = canonical_url(anchor["href"], url)
        if not link or link in seen:
            continue
        path = urlsplit(link).path
        if kind == "markswebb" and not re.fullmatch(r"/blog/[^/]+/?", path):
            continue
        if kind == "pymnts" and not re.fullmatch(r"/report/[^/]+/[^/]+/?", path):
            continue
        if kind == "finextra" and not re.match(r"/(newsarticle|pressarticle|featurearticle)/\d+/", path):
            continue
        if kind == "trendhunter" and not re.fullmatch(r"/trends/[^/]+/?", path):
            continue
        if kind == "springwise" and (
            not re.fullmatch(r"/[^/]+/[^/]+/?", path)
            or path.split("/")[1] in ("content", "category", "feature-type", "my-springwise")
        ):
            continue
        heading = anchor.select_one(".b-article__title, h2, h3, h4")
        title = clean_text((heading or anchor).get_text(" ", strip=True))
        if not title:
            continue
        seen.add(link)
        result.append({"url": link, "title": title, "text": "", "published_at": None})
    if not result:
        raise ValueError("на странице не найдены публикации: проверьте доступ и разметку")
    return result


def parse_feed(url, data):
    root = ET.fromstring(data)
    if root.tag not in ("rss", "{http://www.w3.org/2005/Atom}feed", "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF"):
        raise ValueError("вместо RSS получена другая страница")
    result, seen = [], set()
    for item in root.findall("./channel/item"):
        link = canonical_url(item.findtext("link") or "", url)
        title = clean_text(item.findtext("title"))
        if not link or not title or link in seen:
            continue
        seen.add(link)
        result.append({
            "url": link, "title": title,
            "text": clean_text(BeautifulSoup(item.findtext("description") or "", "html.parser").get_text(" ")),
            "published_at": parse_date(item.findtext("pubDate")),
        })
    if not result:
        raise ValueError("RSS не содержит публикаций")
    return result


def discover(kind, url):
    try:
        return parse_listing(kind, url, fetch(url))
    except (urllib.error.HTTPError, ValueError) as error:
        if isinstance(error, urllib.error.HTTPError):
            error.close()
        if kind not in FEEDS:
            raise
        return parse_feed(url, fetch(FEEDS[kind]))


def json_nodes(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from json_nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from json_nodes(child)


def parse_article(kind, item, data):
    soup = BeautifulSoup(data, "html.parser")
    structured = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            structured.extend(json_nodes(json.loads(script.string or script.get_text())))
        except (ValueError, TypeError):
            continue
    articles = [node for node in structured if set(
        node.get("@type", []) if isinstance(node.get("@type"), list) else [node.get("@type")]
    ) & {"Article", "NewsArticle", "BlogPosting", "Report"}]

    result = dict(item)
    heading = soup.find("h1")
    if heading:
        result["title"] = clean_text(heading.get_text(" ", strip=True))
    published = soup.select_one('meta[property="article:published_time"], meta[name="date"], time[datetime]')
    if published:
        result["published_at"] = parse_date(published.get("content") or published.get("datetime")) or result["published_at"]
    for article in articles:
        result["published_at"] = parse_date(article.get("datePublished")) or result["published_at"]

    # Never analyse a login/challenge page or a subscriber-only teaser.
    if any(node.get("isAccessibleForFree") in (False, "false", "False") for node in articles):
        raise ValueError("полный текст требует подписки")
    for tag in soup.select("script, style, nav, footer, aside, form, .related, .related-posts, .newsletter, .share, .social-share, .sharing"):
        tag.decompose()
    selectors = {
        "markswebb": ".article__section.js-blog-post, .article__content, .article__text, .blog-detail__content",
        "finextra": ".news-body, .article-body, .newsarticle-body, [itemprop=articleBody]",
        "pymnts": ".entry-content, .article-content, .report-content, [itemprop=articleBody]",
        "trendhunter": "#article-body, .article-body, .description, [itemprop=articleBody]",
        "springwise": ".post-main-content .paywall-content, .post-main-content, .entry-content, .post-content, .article-content, [itemprop=articleBody]",
    }
    container = None
    for selector in selectors[kind].split(","):
        container = soup.select_one(selector.strip())
        if container:
            break
    if not container:
        container = soup.find("article")
    body = next((node.get("articleBody") for node in articles if isinstance(node.get("articleBody"), str)), "")
    if not body and container:
        body = "\n".join(clean_text(p.get_text(" ", strip=True)) for p in container.select("h2, h3, p, li"))
    text = clean_text(body)
    if len(text) < MIN_TEXT:
        raise ValueError("недостаточно открытого текста статьи; материал не отправлен модели")
    result["text"] = text[:MAX_TEXT]
    return result


def read_article(kind, item):
    return parse_article(kind, item, fetch(item["url"]))
