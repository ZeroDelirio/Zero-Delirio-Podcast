"""Lectura de RSS/Atom y extracción de texto de páginas públicas."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import logging
import json
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from noticias.models import Article, unit_id

log = logging.getLogger(__name__)
MAX_BYTES = 5_000_000


def fetch(url: str, timeout: int) -> bytes:
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("Se requiere una URL HTTP(S)")
    request = Request(url, headers={"User-Agent": "ZeroDelirio/0.2 (RSS reader)"})
    with urlopen(request, timeout=timeout) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Documento demasiado grande")
    return data


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("URL de noticia inválida")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", urlencode(query), ""))


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer", "header", "aside", "noscript",
                   "figure", "figcaption", "audio", "video"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header", "aside", "noscript",
                   "figure", "figcaption", "audio", "video") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())

    def text(self):
        return re.sub(r"\s+", " ", " ".join(self.parts)).strip()


def plain(value: str) -> str:
    from html import unescape
    parser = TextParser()
    parser.feed(unescape(value or ""))
    return parser.text()


def parse_date(value: str) -> datetime | None:
    if not value:
        return None
    try:
        try:
            date = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            date = parsedate_to_datetime(value.strip())
        if date.tzinfo is None:
            return None
        return date.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed(raw: bytes, feed: dict, now: datetime, limit: int) -> list[Article]:
    root = ET.fromstring(raw)
    articles = []
    entries = [e for e in root.iter() if local_name(e.tag) in ("item", "entry")]
    for entry in entries[:limit]:
        fields = {}
        link = ""
        for child in entry:
            key = local_name(child.tag)
            value = "".join(child.itertext()).strip()
            if key == "link":
                if child.attrib.get("rel", "alternate") == "alternate":
                    link = child.attrib.get("href") or value or link
            else:
                fields[key] = value
        if feed.get("discovery_source"):
            source_node = next((child for child in entry if local_name(child.tag) == "source"), None)
            expected = feed["discovery_source"].casefold()
            source_url = source_node.get("url", "") if source_node is not None else ""
            host = (urlsplit(source_url).hostname or "").casefold()
            if host != expected and not host.endswith("." + expected):
                continue
        date = parse_date(fields.get("pubdate") or fields.get("published") or
                          fields.get("date") or fields.get("updated") or "")
        try:
            url = canonical_url(link)
        except ValueError:
            continue
        title = plain(fields.get("title", ""))
        if feed.get("discovery_source"):
            suffix = " - " + feed["publisher"]
            if title.endswith(suffix):
                title = title[:-len(suffix)]
        if not title or not date:
            continue
        body = plain(fields.get("summary") or fields.get("description") or
                     fields.get("encoded") or fields.get("content") or "")
        articles.append(Article(unit_id(url), url, title, body, "feed_excerpt",
                                feed["publisher"], feed["publisher"], date.isoformat(),
                                now.isoformat(), fields.get("source", ""),
                                topic_hint=feed.get("topic", "general")))
        if feed.get("discovery_source"):
            articles[-1].body = title
            articles[-1].origin = "discovery_metadata"
    return articles


def resolve_discovery(article: Article, timeout: int):
    """Conserva el enlace de descubrimiento si no se obtiene el original."""
    try:
        from googlenewsdecoder import gnewsdecoder
        result = gnewsdecoder(article.url, timeout=min(timeout, 8))
        url = result.get("decoded_url", "") if result.get("success") else ""
        host = (urlsplit(url).hostname or "").lower()
        if host == "reuters.com" or host.endswith(".reuters.com"):
            article.url = canonical_url(url)
            article.id = unit_id(article.url)
            article.origin = "resolved_discovery"
    except Exception as exc:
        log.info("No se pudo resolver el enlace de descubrimiento: %s", exc)



def extract_body(raw: bytes, url: str) -> str | None:
    """Extrae texto principal y descarta elementos habituales ajenos al artículo."""
    from lxml import html
    from trafilatura import extract

    try:
        tree = html.fromstring(raw)
        for node in tree.xpath("//figure|//figcaption|//audio|//video|//nav|//footer|//aside|//form|//iframe"):
            node.drop_tree()
        for node in tree.xpath("//*[contains(translate(@class, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'advert') or "
                               "contains(translate(@class, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'caption') or "
                               "contains(translate(@class, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'newsletter')]"):
            if node.getparent() is not None:
                node.drop_tree()
        cleaned = html.tostring(tree, encoding="unicode")
        body = extract(cleaned, url=url, include_comments=False, include_tables=False,
                       include_images=False, include_links=False, favor_precision=True)
        if not body:
            return None
        lines = []
        for line in body.splitlines():
            line = re.sub(r"\s+", " ", line).strip()
            if line and not re.search(
                r"^(advertisement|advertising|sign up for|subscribe to|listen to this article|"
                r"hide caption|toggle caption|download embed|publicidad)\b", line, re.I
            ):
                lines.append(line)
        return "\n".join(lines) or None
    except Exception as exc:
        log.info("No se pudo extraer el cuerpo de %s: %s", url, exc)
        return None


def reference_links(raw: bytes, url: str) -> list[dict]:
    from lxml import html
    try:
        tree = html.fromstring(raw)
        nodes = tree.xpath("//article//a[@href]") or tree.xpath("//main//a[@href]")
        result, seen = [], set()
        for node in nodes[:100]:
            try:
                link = canonical_url(urljoin(url, node.get("href", "")))
            except ValueError:
                continue
            if link != url and link not in seen:
                seen.add(link)
                result.append({"url": link, "label": " ".join(node.text_content().split())[:160]})
        return result[:50]
    except Exception:
        return []


def enrich(article: Article, timeout: int) -> None:
    try:
        if article.origin == "discovery_metadata":
            resolve_discovery(article, timeout)
            if article.origin == "discovery_metadata":
                return
        raw = fetch(article.url, timeout)
        body = extract_body(raw, article.url)
        if body and len(body) >= 180:
            article.body = body[:40000]
            article.body_kind = "article_extract"
            if article.origin == "resolved_discovery":
                article.origin = "report"
            article.references = reference_links(raw, article.url)
    except Exception as exc:
        log.info("No se pudo ampliar %s: %s", article.url, exc)


def collect(feeds: list[dict], now: datetime, app: dict, stats=None) -> list[Article]:
    found = {}
    for feed in feeds:
        detail = {"publisher": feed["publisher"], "recent": 0, "added": 0, "error": None}
        if stats is not None:
            stats.append(detail)
        try:
            items = parse_feed(fetch(feed["url"], app["fetch_timeout"]), feed, now,
                               app["max_articles_per_feed"])
            for article in items:
                age = (now - datetime.fromisoformat(article.published_at)).total_seconds()
                if 0 <= age <= app["lookback_hours"] * 3600:
                    detail["recent"] += 1
                    if article.id not in found:
                        detail["added"] += 1
                    found.setdefault(article.id, article)
        except Exception as exc:
            detail["error"] = str(exc)
            log.warning("Fuente %s no disponible: %s", feed["name"], exc)
    return list(found.values())
