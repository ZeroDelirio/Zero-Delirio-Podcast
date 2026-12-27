"""Agrupación final de sucesos seleccionados."""
from difflib import SequenceMatcher
import re
import unicodedata

from noticias.schemas import STRING, array_schema, object_schema
from noticias.services.diagnostics import feedback

PAIR_SCHEMA = object_schema({"pairs": array_schema(object_schema({
    "left": STRING, "right": STRING, "reason": STRING
}))})


def normalized_title(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"[^\W\d_]+|\d+", "".join(
        c for c in text if not unicodedata.combining(c))))


def deduplicate_stories(stories, model):
    if len(stories) < 2:
        return stories
    by_id = {s.article.id: s for s in stories}
    pairs = []
    for i, left in enumerate(stories):
        for right in stories[i + 1:]:
            a, b = normalized_title(left.headline), normalized_title(right.headline)
            if a and a == b and (
                left.event_date == right.event_date or not left.event_date or not right.event_date
            ):
                pairs.append((left.article.id, right.article.id, "Titulares idénticos y fecha compatible"))
    try:
        result = model.generate(
            "Detecta pares de noticias que describen exactamente el mismo suceso concreto. "
            "Compara actores, acción, lugar y fecha. Dos avances distintos del mismo conflicto "
            "o dos resultados del mismo torneo son noticias distintas. Devuelve solo pares "
            "con evidencia clara y una razón breve. Usa los identificadores proporcionados.",
            {"stories": [{"id": s.article.id, "headline": s.headline, "summary": s.summary,
                          "event_date": s.event_date} for s in stories],
             "similar_titles": [(l.article.id, r.article.id) for i, l in enumerate(stories)
                                 for r in stories[i+1:] if SequenceMatcher(None, normalized_title(l.headline),
                                     normalized_title(r.headline)).ratio() >= .85]}, PAIR_SCHEMA)
        candidates = result.get("pairs", [])
        if not isinstance(candidates, list):
            raise ValueError("La lista de pares no es válida")
        pairs.extend((p["left"], p["right"], str(p.get("reason", "")))
                     for p in candidates if isinstance(p, dict)
                     and isinstance(p.get("left"), str) and isinstance(p.get("right"), str)
                     and p["left"] in by_id and p["right"] in by_id)
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        feedback("Comparación semántica no disponible", error=str(exc))
    parent = {key: key for key in by_id}
    def root(key):
        while parent[key] != key:
            key = parent[key]
        return key
    order = {s.article.id: i for i, s in enumerate(stories)}
    for left, right, reason in pairs:
        a, b = root(left), root(right)
        if a == b:
            continue
        if order[a] > order[b]:
            a, b = b, a
        parent[b] = a
        feedback("Suceso duplicado agrupado", primary=a, duplicate=b, reason=reason)
    for story in stories:
        target = by_id[root(story.article.id)]
        if target is story:
            continue
        articles = {a.id: a for a in [*target.related, story.article, *story.related]}
        articles.pop(target.article.id, None)
        target.related = list(articles.values())
        target.same_event_ids = list(dict.fromkeys([target.article.id, *target.same_event_ids,
                                                     story.article.id, *story.same_event_ids]))
        target.source_notes.extend(n for n in story.source_notes if n not in target.source_notes)
    return [s for s in stories if root(s.article.id) == s.article.id]
