"""Búsqueda adicional de noticias mediante el índice público de GDELT."""
from datetime import datetime, timezone
import json
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from noticias.adapters.feeds import canonical_url, extract_body, fetch
from noticias.models import unit_id


def recognized_publisher(url: str, domains: dict) -> str | None:
    host = (urlsplit(url).hostname or "").lower()
    for domain, publisher in domains.items():
        domain = domain.lower().strip(".")
        if host == domain or host.endswith("." + domain):
            return publisher
    return None


class GdeltResearch:
    def __init__(self, domains: dict, timeout: int, limit: int):
        self.domains = domains
        self.timeout = timeout
        self.limit = limit

    def search(self, query: str, excluded: set[str]) -> list[dict]:
        params = urlencode({"query": query, "mode": "artlist", "format": "json",
                            "maxrecords": 30, "timespan": "30d", "sort": "datedesc"})
        request = Request("https://api.gdeltproject.org/api/v2/doc/doc?" + params,
                          headers={"User-Agent": "ZeroDelirio/0.2"})
        with urlopen(request, timeout=self.timeout) as response:
            payload = json.load(response)
        results, used, attempts = [], set(excluded), 0
        for item in payload.get("articles", []):
            try:
                url = canonical_url(item.get("url", ""))
                publisher = recognized_publisher(url, self.domains)
                if not publisher or url in used:
                    continue
                used.add(url)
                if attempts >= self.limit * 3:
                    break
                attempts += 1
                body = extract_body(fetch(url, self.timeout), url)
                if not body or len(body) < 180:
                    continue
                seen = None
                if item.get("seendate"):
                    try:
                        seen = datetime.strptime(item["seendate"], "%Y%m%dT%H%M%SZ").replace(
                            tzinfo=timezone.utc).isoformat()
                    except ValueError:
                        pass
                results.append({"id": unit_id(url), "source": publisher, "url": url,
                                "title": item.get("title", ""), "body": body[:3500],
                                "indexed_at": seen, "published_at": None,
                                "origin": "research", "body_kind": "article_extract"})
                if len(results) >= self.limit:
                    break
            except (ValueError, OSError):
                continue
        return results


class WikipediaContext:
    """Contexto enciclopédico complementario. No verifica sucesos de última hora."""
    def __init__(self, timeout: int, limit: int):
        self.timeout = timeout
        self.limit = limit

    def search(self, query: str, excluded: set[str]) -> list[dict]:
        params = urlencode({"action": "query", "generator": "search", "gsrsearch": query,
                            "gsrlimit": self.limit, "prop": "extracts|info", "explaintext": 1,
                            "exintro": 1, "inprop": "url", "format": "json"})
        request = Request("https://en.wikipedia.org/w/api.php?" + params,
                          headers={"User-Agent": "ZeroDelirio/0.2 (local research tool)"})
        with urlopen(request, timeout=self.timeout) as response:
            payload = json.load(response)
        pages = payload.get("query", {}).get("pages", {}).values()
        results = []
        for page in sorted(pages, key=lambda p: p.get("index", 999)):
            url, body = page.get("fullurl"), page.get("extract")
            if not url or url in excluded or not body:
                continue
            results.append({"id": unit_id(url), "source": "Wikipedia",
                            "url": url, "title": page.get("title", ""), "body": body[:3500],
                            "indexed_at": None, "published_at": None, "origin": "encyclopedia",
                            "body_kind": "encyclopedia_intro"})
        return results


class ResearchService:
    def __init__(self, domains: dict, timeout: int, limit: int):
        self.news = GdeltResearch(domains, timeout, limit)
        self.context = WikipediaContext(timeout, limit)

    def search(self, query: str, excluded: set[str]) -> list[dict]:
        import logging
        log = logging.getLogger(__name__)
        try:
            results = self.news.search(query, excluded)
            if results:
                return results
        except (OSError, ValueError) as exc:
            log.warning("Índice de noticias no disponible, se consulta contexto enciclopédico: %s", exc)
        return self.context.search(query, excluded)
