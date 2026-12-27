"""Selección editorial de novedades y contraste con atribución por documento."""
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
import logging
import re
from zoneinfo import ZoneInfo

from noticias.adapters.llm import LocalModel, ModelOutputError
from noticias.models import Article, Story, utc_now
from noticias.schemas import STRING, array_schema, object_schema
from noticias.services.diagnostics import feedback
from noticias.services.dedup import deduplicate_stories

log = logging.getLogger(__name__)
TOPICS = ["economy", "technology", "markets", "science", "health", "international_sports",
          "international_agreements", "international_affairs", "national_politics", "local",
          "entertainment", "environment", "social", "other"]
KINDS = ["fact", "statement", "hypothesis"]

RANK_SCHEMA = object_schema({
    "importance": {"type": "integer", "minimum": 0, "maximum": 100},
    "distinctiveness": {"type": "integer", "minimum": 0, "maximum": 100},
    "reason": STRING,
    "topic": {"type": "string", "enum": TOPICS},
    "development_kind": {"type": "string", "enum": ["new_event", "significant_update", "analysis", "old", "unknown"]},
    "development_date": {"type": ["string", "null"]},
    "development_quote": STRING
})
IMPACT_SCHEMA = object_schema({"importance": RANK_SCHEMA["properties"]["importance"], "reason": STRING})
NOTE_SCHEMA = object_schema({
    "source_id": STRING, "kind": {"type": "string", "enum": KINDS},
    "attributed_to": STRING, "statement": STRING
})
VERIFY_SCHEMA = object_schema({
    "headline": STRING, "summary": STRING, "event_date": {"type": ["string", "null"]},
    "status": {"type": "string", "enum": ["corroborated", "single_source", "conflicting", "insufficient"]},
    "reason": STRING, "central_claim": STRING, "information_origin": STRING,
    "origin_urls": array_schema(STRING), "evidence_ids": array_schema(STRING),
    "same_event_ids": array_schema(STRING), "source_notes": array_schema(NOTE_SCHEMA)
})


@dataclass
class Evaluation:
    article: Article
    score: int
    reason: str
    topic: str
    kind: str
    development_date: str | None
    quote: str
    distinctiveness: int = 0


def shortlist(articles: list[Article], limit: int) -> list[Article]:
    """Reparte plazas por medio y alterna temas dentro de cada medio."""
    if limit <= 0:
        return []
    groups = defaultdict(lambda: defaultdict(deque))
    seen = set()
    for article in sorted(articles, key=lambda a: a.published_at, reverse=True):
        if article.id in seen:
            continue
        seen.add(article.id)
        groups[article.publisher][article.topic_hint].append(article)
    publishers = deque(deque(topics.values()) for topics in groups.values())
    result = []
    while publishers and len(result) < limit:
        topics = publishers.popleft()
        group = topics.popleft()
        result.append(group.popleft())
        if group:
            topics.append(group)
        if topics:
            publishers.append(topics)
    return result


STOP = set("the a an in on at for to of and or with from by is are as after this that de la el los las en y un una por con del le les des et".split())


def tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[^\W\d_]+", text.lower(), re.UNICODE)
            if len(t) >= 4 and t not in STOP}


def related_articles(anchor: Article, pool: list[Article], limit: int) -> list[Article]:
    title = tokens(anchor.title)
    context = title | tokens(anchor.body[:1200])
    frequency = Counter(t for a in pool for t in tokens(a.title))
    scored = []
    for article in pool:
        if article.id == anchor.id:
            continue
        other = tokens(article.title)
        overlap = len(title & other)
        shared = len(context & other)
        distinctive = {t for t in context & tokens(article.body[:1200])
                       if frequency[t] <= max(2, len(pool) // 10)}
        if overlap >= 2 or (overlap >= 1 and shared >= 3) or len(distinctive) >= 4:
            scored.append((overlap * 3 + shared + len(distinctive), article))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    result, publishers = [], set()
    for _, article in scored:
        if article.publisher not in publishers:
            result.append(article)
            publishers.add(article.publisher)
            if len(result) >= limit:
                break
    return result


def document(article: Article) -> dict:
    return {"id": article.id, "title": article.title, "body": article.body[:3500],
            "body_kind": article.body_kind, "source": article.source,
            "publisher": article.publisher, "topic_hint": article.topic_hint, "published_at": article.published_at,
            "url": article.url, "origin": article.origin,
            "references": [r["url"] for r in article.references[:30]]}


def normalized(text: str) -> str:
    return " ".join(text.casefold().split())


class Editorial:
    def __init__(self, model: LocalModel, language: str, max_related: int, enrich_related=None,
                 now: datetime | None = None, lookback_hours: int = 24, timezone_name: str = "Europe/Madrid",
                 rank_model: LocalModel | None = None):
        self.model = model
        self.rank_model = rank_model if rank_model is not None else model
        self.language = language
        self.max_related = max_related
        self.enrich_related = enrich_related
        self.now = now or utc_now()
        self.zone = ZoneInfo(timezone_name)
        self.cutoff = self.now - timedelta(hours=lookback_hours)

    def evaluate(self, article: Article) -> Evaluation | None:
        result = self.rank_model.generate(
            f"Evalúa la importancia internacional de 0 a 100 por impacto humano, alcance y consecuencias. "
            f"Usa 0-19 para trivial, 20-39 para impacto local relevante, 40-59 para impacto "
            f"sectorial significativo, 60-79 para impacto internacional y 80-100 para impacto global "
            f"excepcional. Valora avances científicos, sanitarios, económicos, tecnológicos y ambientales "
            f"por sus consecuencias en su propio campo. Puntúa también distinctiveness de 0 a 100 "
            f"según lo inusual, concreto o sorprendente del hecho, independientemente de su impacto. "
            f"Clasifica el tema principal. economy "
            f"incluye empleo, inflación y actividad económica, markets incluye índices y movimientos "
            f"bursátiles, technology incluye tecnología digital e ingeniería, science descubrimientos "
            f"e investigación, health medicina y salud pública, international_sports competiciones "
            f"internacionales, international_agreements tratados y acuerdos entre países, "
            f"international_affairs conflictos y diplomacia internacional, national_politics política "
            f"nacional, local accidentes y sucesos locales, entertainment celebridades, cine y videojuegos, "
            f"environment clima y ecosistemas, social tendencias y temas sociales. Usa other al final. "
            f"Identifica el avance concreto "
            f"que aporta esta noticia. new_event es un suceso nuevo, significant_update es un avance "
            f"sustancial de un proceso en curso, analysis es análisis sin avance, old es información "
            f"antigua y unknown indica falta de evidencia. Una guerra en curso por sí sola no es un avance. "
            f"development_date es la fecha AAAA-MM-DD del avance explícito, o null si se desconoce. "
            f"Una revelación nueva puede fecharse al día de publicación solo si el texto indica que se "
            f"reveló entonces. Copia en development_quote una cita literal breve del texto que sustente "
            f"el avance y su fecha. Explica la puntuación en {self.language}.",
            document(article), RANK_SCHEMA)
        try:
            score, topic, kind = result["importance"], result["topic"], result["development_kind"]
            reason, day, quote = result["reason"], result["development_date"], result["development_quote"]
            if type(score) is not int or not 0 <= score <= 100 or topic not in TOPICS:
                return None
            if kind not in ("new_event", "significant_update") or not isinstance(reason, str):
                return None
            if not isinstance(quote, str) or len(quote.strip()) < 12:
                return None
            if normalized(quote) not in normalized(article.title + " " + article.body[:3500]):
                return None
            if not isinstance(day, str):
                return None
            parsed = date.fromisoformat(day[:10])
            if not (self.cutoff.astimezone(self.zone).date() <= parsed <= self.now.astimezone(self.zone).date()):
                return None
            distinct = result.get("distinctiveness", 0)
            if type(distinct) is not int or not 0 <= distinct <= 100:
                distinct = 0
            return Evaluation(article, score, reason, topic, kind, parsed.isoformat(), quote, distinct)
        except (KeyError, TypeError, ValueError):
            return None

    def rank(self, articles: list[Article], progress=None) -> list[Evaluation]:
        ranked, valid_responses = [], 0
        for index, article in enumerate(articles, 1):
            log.debug("Evaluando candidato %s/%s", index, len(articles))
            try:
                evaluation = self.evaluate(article)
                valid_responses += 1
                feedback("Evaluación editorial", article_id=article.id,
                         result=({"importance": evaluation.score, "reason": evaluation.reason,
                                  "topic": evaluation.topic, "distinctiveness": evaluation.distinctiveness,
                                  "date": evaluation.development_date, "quote": evaluation.quote}
                                 if evaluation else "Sin avance reciente verificable"))
                if evaluation:
                    ranked.append(evaluation)
            except ModelOutputError as exc:
                feedback("Evaluación editorial fallida", article_id=article.id, error=str(exc))
                log.exception("No se pudo evaluar %s", article.id)
            if progress and (index % 10 == 0 or index == len(articles)):
                progress(index, len(articles))
        if articles and not valid_responses:
            raise RuntimeError("No se pudo evaluar ningún candidato")
        return sorted(ranked, key=lambda e: e.score, reverse=True)

    def verify(self, evaluation: Evaluation, pool: list[Article]) -> Story:
        article = evaluation.article
        related = related_articles(article, pool, self.max_related)
        if self.enrich_related:
            for candidate in related:
                self.enrich_related(candidate)
        result = self.model.generate(
            f"Contrasta el avance concreto de la noticia principal con los candidatos. Distingue "
            f"el mismo avance de otros sucesos del mismo tema. same_event_ids contiene los IDs de "
            f"artículos sobre ese mismo avance, incluida la principal. evidence_ids contiene los IDs "
            f"que respaldan la afirmación central. Usa corroborated solo si dos medios independientes "
            f"respaldan esa afirmación, single_source si hay una sola fuente, conflicting si discrepan "
            f"e insufficient si falta evidencia. Una republicación del mismo origen no es independiente. "
            f"Escribe un headline informativo breve en {self.language}, sin clickbait. Atribuye "
            f"en el titular las acusaciones, declaraciones e hipótesis. En central_claim "
            f"expresa una afirmación central concreta. En source_notes atribuye cada matiz a su source_id, "
            f"clasifícalo como fact, statement o hypothesis e indica la persona u organismo que lo afirma "
            f"en attributed_to. Una opinión, acusación, predicción o postura debe marcarse "
            f"statement o hypothesis aunque aparezca en un titular. fact se reserva para sucesos "
            f"descritos como ocurridos con evidencia documental. Incluye notas de la fuente principal "
            f"y de las citadas. Cada source_id de source_notes debe pertenecer a same_event_ids. "
            f"Excluye de las notas y el resumen los documentos que solo dan contexto histórico. "
            f"Conserva el nombre original de los tribunales y organismos en todo el texto, incluido "
            f"el titular. No les atribuyas un rango ni una jurisdicción que no figuren en la fuente. "
            f"El resumen de 2 a 4 "
            f"frases debe integrar diferencias relevantes con atribución explícita y distinguir hechos, "
            f"declaraciones e hipótesis. No conviertas alegaciones en hechos. event_date es la fecha del "
            f"suceso principal si consta explícitamente, o null. En information_origin indica el origen "
            f"conocido o desconocido. origin_urls solo puede contener enlaces proporcionados al origen. "
            f"Explica el contraste en {self.language}.",
            {"primary": document(article), "development": evaluation.quote,
             "candidates": [document(a) for a in related]}, VERIFY_SCHEMA)
        allowed = {a.id: a for a in [article, *related]}
        def ids_for(key):
            ids = result.get(key)
            if not isinstance(ids, list) or not all(isinstance(i, str) and i in allowed for i in ids):
                raise ValueError(f"{key} inválidos")
            return list(dict.fromkeys(ids))

        ids, same = ids_for("evidence_ids"), ids_for("same_event_ids")
        if article.id not in same:
            same.insert(0, article.id)
        if any(i not in same for i in ids):
            raise ValueError("Agrupación de sucesos inválida")
        status = result.get("status")
        if status not in ("corroborated", "single_source", "conflicting", "insufficient"):
            raise ValueError("Estado inválido")
        reason = result.get("reason")
        if status == "corroborated" and (
            article.id not in ids or len({allowed[i].publisher for i in ids
                                         if allowed[i].origin not in ("discovery_metadata", "resolved_discovery")}) < 2
        ):
            status = "insufficient"
            reason = str(reason) + " Faltan dos medios distintos citados."
        if article.origin in ("discovery_metadata", "resolved_discovery") and not any(
                allowed[i].origin not in ("discovery_metadata", "resolved_discovery")
                and allowed[i].body_kind == "article_extract" for i in ids):
            status = "insufficient"
            reason = str(reason) + " El enlace de descubrimiento solo aporta el titular."
        for key in ("headline", "summary", "central_claim", "information_origin", "reason"):
            if not isinstance(result.get(key), str) or not result[key].strip():
                raise ValueError(f"{key} inválido")
        feedback("Contraste editorial", article_id=article.id, status=status, reason=reason)
        event = result.get("event_date")
        if event is not None:
            try:
                if date.fromisoformat(event).isoformat() != event:
                    raise ValueError()
            except (TypeError, ValueError):
                event = None
        notes = result.get("source_notes")
        if not isinstance(notes, list) or not notes:
            raise ValueError("Notas de fuentes inválidas")
        for note in notes:
            if (not isinstance(note, dict) or note.get("source_id") not in same
                or note.get("kind") not in KINDS or not isinstance(note.get("statement"), str)
                or not isinstance(note.get("attributed_to"), str)):
                raise ValueError("Nota de fuente inválida")
        urls = result.get("origin_urls")
        if not isinstance(urls, list) or not all(isinstance(u, str) for u in urls):
            raise ValueError("Enlaces de origen inválidos")
        available = {r["url"] for a in allowed.values() for r in a.references[:30]}
        urls = list(dict.fromkeys(u for u in urls if u in available))
        return Story(article=article, importance=evaluation.score, importance_reason=evaluation.reason,
                     summary=result["summary"], event_date=event, verification=status,
                     verification_reason=reason, evidence_ids=ids, related=related,
                     information_origin=result["information_origin"], origin_urls=urls,
                     central_claim=result["central_claim"], headline=result["headline"],
                     topic=evaluation.topic, development_kind=evaluation.kind,
                     development_date=evaluation.development_date, development_quote=evaluation.quote,
                     same_event_ids=same, source_notes=notes)

    def review_impact(self, evaluation: Evaluation) -> Evaluation:
        """Segunda lectura del impacto sin cambiar el avance, la fecha ni la cita validados."""
        result = self.model.generate(
            "Valora solo el impacto documentado del avance por alcance, personas afectadas y "
            "consecuencias. Distingue hechos y declaraciones de posibles efectos futuros. "
            "Usa 0-19 para trivial, 20-39 para impacto local relevante, 40-59 para impacto "
            "sectorial significativo, 60-79 para impacto internacional y 80-100 para impacto global "
            f"excepcional. Justifica la puntuación con datos de la fuente en {self.language}.",
            {"article": document(evaluation.article), "development": evaluation.quote}, IMPACT_SCHEMA)
        score, reason = result.get("importance"), result.get("reason")
        if type(score) is not int or not 0 <= score <= 100 or not isinstance(reason, str) or not reason.strip():
            raise ModelOutputError("Revisión de importancia inválida")
        feedback("Revisión de importancia", article_id=evaluation.article.id,
                 original=evaluation.score, revised=score, reason=reason)
        return replace(evaluation, score=score, reason=reason)

    def build(self, candidates: list[Article], pool: list[Article], limit: int,
              min_importance: int, quotas: dict[str, int], min_quota_importance: int | None = None,
              max_per_topic: int = 3, ranked: list[Evaluation] | None = None,
              tiers: dict | None = None, max_per_publisher: int = 2,
              singular_threshold: int = 75) -> list[Story]:
        floor = min_importance if min_quota_importance is None else min_quota_importance
        evaluations = self.rank(candidates) if ranked is None else ranked
        tiers = tiers or {}
        def priority(e):
            bonus = 10 if e.topic in tiers.get("daily", []) else 5 if e.topic in tiers.get("medium", []) else 0
            return e.score + bonus
        # Umbral relativo guiado por cuotas: se conserva el orden por prioridad y se
        # toma un conjunto de trabajo acotado para que las plazas reservadas y el
        # relleno tengan material incluso cuando la puntuación absoluta deriva por
        # debajo de las bandas. min_importance se reserva como listón de plazas premium.
        quota_sum = sum(quotas.values())
        ranked = sorted(evaluations, key=priority, reverse=True)
        working = ranked[:max(quota_sum, 1)]
        stories, consumed, attempted = [], set(), set()

        def consider(e):
            if e.article.id in consumed or e.article.id in attempted:
                return False
            attempted.add(e.article.id)
            log.debug("Contrastando noticia %s", e.article.id)
            try:
                story = self.verify(e, pool)
            except ValueError as exc:
                feedback("Contraste inválido", article_id=e.article.id, error=str(exc))
                log.warning("Se omitió un candidato por contraste inválido: %s (%s)", e.article.id, exc)
                log.debug("Detalle del contraste inválido", exc_info=True)
                return False
            if story.article.origin in ("discovery_metadata", "resolved_discovery") and story.verification == "insufficient":
                return False
            stories.append(story)
            consumed.update(story.same_event_ids)
            consumed.add(e.article.id)
            return True

        for topic, minimum in quotas.items():
            for e in ranked:
                if len(stories) >= limit or sum(s.topic == topic for s in stories) >= minimum:
                    break
                if e.topic == topic and e.score >= floor:
                    consider(e)
            if sum(s.topic == topic for s in stories) < minimum:
                log.info("Cuota %s sin suficientes novedades elegibles", topic)
        def fill_slots(options, min_score, cap=None):
            target = cap if cap is not None else limit
            for e in options:
                if len(stories) >= target:
                    break
                if e.score < min_score:
                    continue
                if (sum(s.topic == e.topic for s in stories) < max_per_topic and
                    sum(s.article.publisher == e.article.publisher for s in stories) < max_per_publisher):
                    consider(e)
            # Si faltan temas elegibles, se permite completar las plazas restantes.
            for e in options:
                if len(stories) >= target:
                    break
                if e.score >= min_score:
                    consider(e)

        # Relleno relativo hasta la suma de cuotas: se usa el piso de cuota (no
        # min_importance) para alcanzar la visibilidad reservada antes de abrir
        # plazas premium. min_importance queda como listón exclusivo de premium.
        fill_slots(working, floor, cap=quota_sum)
        fill_slots(ranked, min_importance)
        # Reserva una plaza para un hecho singular cuando exista evidencia suficiente.
        singular = sorted(evaluations, key=lambda e: e.distinctiveness, reverse=True)
        if singular and singular[0].distinctiveness >= singular_threshold and not any(
                s.article.id == singular[0].article.id for s in stories):
            removable = next((s for s in reversed(stories)
                              if sum(x.topic == s.topic for x in stories) > quotas.get(s.topic, 0)), None)
            if len(stories) < limit or removable:
                if consider(singular[0]) and len(stories) > limit:
                    stories.remove(removable)
        if (not attempted or len(stories) < quota_sum) and ranked and limit > 0:
            # La banda de cuotas puede contener solo temas sin cuota o quedar corta
            # tras el relleno relativo. Revisión única y acotada del shortlist.
            shortlist_for_review = ranked[:max(limit, quota_sum)]
            log.info("Recuento insuficiente (%d de %d plazas reservadas). Segunda lectura de %d avances",
                     len(stories), quota_sum, len(shortlist_for_review))
            revised = []
            for e in shortlist_for_review:
                try:
                    revised.append(self.review_impact(e))
                except ModelOutputError as exc:
                    feedback("Revisión inválida", article_id=e.article.id, error=str(exc))
            if not revised:
                raise ModelOutputError("No se obtuvo una revisión de impacto válida")
            revised_sorted = sorted(revised, key=priority, reverse=True)
            fill_slots(revised_sorted, floor, cap=quota_sum)
            fill_slots(revised_sorted, min_importance)
        if attempted and not stories:
            raise RuntimeError(f"No se obtuvo un contraste válido en {len(attempted)} intentos")
        if not stories:
            log.warning("Sin noticias elegibles tras aplicar los criterios editoriales")
        return deduplicate_stories(stories, self.model) if self.model else stories
