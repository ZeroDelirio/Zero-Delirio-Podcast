from dataclasses import dataclass, field, asdict
from hashlib import sha256
from datetime import datetime, timezone


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def unit_id(url: str) -> str:
    return sha256(url.encode("utf-8")).hexdigest()[:32]


@dataclass
class Article:
    id: str
    url: str
    title: str
    body: str
    body_kind: str
    source: str
    publisher: str
    published_at: str
    collected_at: str
    origin: str = ""
    references: list[dict] = field(default_factory=list)
    topic_hint: str = "general"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Story:
    article: Article
    importance: int
    importance_reason: str
    summary: str
    event_date: str | None
    verification: str
    verification_reason: str
    evidence_ids: list[str] = field(default_factory=list)
    related: list[Article] = field(default_factory=list)
    information_origin: str = ""
    origin_urls: list[str] = field(default_factory=list)
    central_claim: str = ""
    headline: str = ""
    topic: str = "other"
    development_kind: str = "unknown"
    development_date: str | None = None
    development_quote: str = ""
    same_event_ids: list[str] = field(default_factory=list)
    source_notes: list[dict] = field(default_factory=list)
