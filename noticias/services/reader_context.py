"""Contexto documental y transiciones para el episodio."""
import re

from noticias.schemas import STRING, array_schema, object_schema
from noticias.services.diagnostics import feedback

SCHEMA = object_schema({"notes": array_schema(object_schema({
    "story": STRING, "context": STRING, "relevance": STRING, "transition": STRING,
    "evidence": array_schema(object_schema({"field": {"type": "string", "enum": ["context", "relevance"]},
                                             "source_id": STRING, "quote": STRING}))
}))})


def clean_aliases(text):
    if not isinstance(text, str):
        return ""
    text = re.sub(r"\s*[([]\s*S\d+(?:\s*,\s*S\d+)*\s*[)\]]", "", text)
    text = re.sub(r"\bS\d+\b", "", text)
    return " ".join(text.split())


def normalized_quote(text):
    return " ".join(text.casefold().split())


def transition_phrase(text):
    phrase = clean_aliases(text).strip(" .")
    phrase = re.sub(r"^(?:Seguimos con|Pasamos al?|Vamos con)\s*", "", phrase, flags=re.I)
    return phrase if 2 <= len(phrase.split()) <= 12 and len(phrase) <= 100 else ""


def prepare_batch(model, items):
    aliases = {f"N{i}": item for i, item in enumerate(items, 1)}
    sources = {}
    for key, item in aliases.items():
        available = item["sources"]
        preferred = [next(iter(available), None), *(n.get("source_id") for n in item.get("source_notes", [])), *available]
        preferred = list(dict.fromkeys(source for source in preferred if source in available))[:3]
        sources[key] = {f"S{i}": source for i, source in enumerate(preferred, 1)}
    stories = []
    for key, item in aliases.items():
        documents = {}
        for alias, source_id in sources[key].items():
            document = item["sources"][source_id]
            documents[alias] = {"title": document.get("title", ""),
                                "body": document.get("body", "")[:3000],
                                "published_at": document.get("published_at")}
        stories.append({"story": key, "title": item["title"], "summary": item["summary"],
                        "documents": documents})
    result = model.generate(
        "Prepara notas para lectores que desean ampliar el episodio. Para cada noticia, "
        "escribe contexto factual adicional y explica por qué importa en una frase clara. "
        "Evita repetir el resumen y las comparaciones con noticias ajenas. Usa únicamente "
        "datos respaldados por los documentos de esa noticia. Explica qué ocurrió, a quién afecta "
        "y por qué importa. Identifica sector y país de empresas cuando consten, partes del "
        "conflicto y alcance temporal. Conserva el estado exacto de una oferta, propuesta o "
        "decisión. Distingue declaraciones e hipótesis. "
        "Incluye en evidence una cita literal por cada campo utilizado. Indica si respalda "
        "context o relevance. Cada afirmación debe estar apoyada directamente por su cita. "
        "Conserva el idioma original de cada cita. "
        "Si falta evidencia, deja el contexto y la relevancia vacíos. "
        "Para transition escribe exclusivamente un grupo nominal de tres a ocho palabras "
        "que identifique el tema concreto de la noticia entrante, como la red eléctrica de Nigeria. "
        "Omite los conectores. No añadas hechos ni menciones fuentes "
        "en la transición. No incluyas identificadores en el texto para lectores.",
        {"stories": stories}, SCHEMA)
    notes = {}
    for note in result.get("notes", []):
        if not isinstance(note, dict):
            continue
        key = note.get("story")
        if not isinstance(key, str) or key not in aliases:
            continue
        evidence = []
        for entry in note.get("evidence", []):
            if not isinstance(entry, dict):
                continue
            field, alias, quote = entry.get("field"), entry.get("source_id"), entry.get("quote")
            if (field not in ("context", "relevance") or not isinstance(alias, str)
                or alias not in sources[key] or not isinstance(quote, str)):
                continue
            source_id = sources[key][alias]
            document = aliases[key]["sources"][source_id]
            quote = normalized_quote(quote)
            body = normalized_quote(document.get("title", "") + " " + document.get("body", "")[:3000])
            if len(quote) >= 15 and quote in body:
                evidence.append({"field": field, "source_id": source_id, "quote": entry["quote"]})
        transition = transition_phrase(note.get("transition"))
        notes[aliases[key]["id"]] = {
            "context": clean_aliases(note.get("context")) if any(e["field"] == "context" for e in evidence) else "",
            "relevance": clean_aliases(note.get("relevance")) if any(e["field"] == "relevance" for e in evidence) else "",
            "transition": transition,
            "source_ids": list(dict.fromkeys(e["source_id"] for e in evidence)),
            "evidence": evidence}
    return notes


def prepare_reader_context(model, items):
    notes = {}
    for start in range(0, len(items), 4):
        try:
            notes.update(prepare_batch(model, items[start:start + 4]))
        except (ValueError, OSError, TypeError, AttributeError) as exc:
            feedback("Notas para lectores no disponibles", error=str(exc))
    feedback("Notas para lectores preparadas", stories=len(notes))
    return notes
