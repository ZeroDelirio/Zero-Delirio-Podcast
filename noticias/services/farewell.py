"""Despedidas basadas en calendario y acontecimientos documentados."""
from datetime import timedelta
import logging
from pathlib import Path
import re
import tomllib

from noticias.schemas import STRING, object_schema

log = logging.getLogger(__name__)
CALENDAR = Path(__file__).resolve().parents[2] / "config" / "calendario-editorial.toml"
EVENT_SCHEMA = object_schema({"name": STRING, "date": STRING, "source_id": STRING, "quote": STRING})
FALLBACK = "Tienes toda la info ampliada y las fuentes en las notas del episodio. ¡Hasta mañana!"
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")


def documented_event(model, items, today):
    """Solo acepta fechas explícitas en el texto de una fuente del episodio."""
    documents = {}
    for item in items:
        for key, source in item.get("sources", {}).items():
            if source.get("body"):
                documents[key] = {"title": source.get("title", ""), "body": source["body"][:1800]}
    if not documents:
        return None
    documents = dict(list(documents.items())[:12])
    aliases = {f"S{i}": key for i, key in enumerate(documents, 1)}
    try:
        result = model.generate(
            "Busca un acontecimiento público importante que se celebre en los próximos tres días "
            "y conste explícitamente en las fuentes: festivo, final deportiva importante o hito "
            "científico. Devuelve name como grupo nominal con artículo, date ISO, source_id y "
            "quote literal que incluya el nombre y la fecha. Si no consta, devuelve cadenas vacías. "
            "No conviertas previsiones en hechos ni inventes eventos.",
            {"today": today.isoformat(), "documents": {a: documents[k] for a, k in aliases.items()}},
            EVENT_SCHEMA)
        alias = result.get("source_id")
        if alias not in aliases:
            return None
        key = aliases[alias]
        quote, name = result.get("quote", ""), result.get("name", "")
        from datetime import date
        day = date.fromisoformat(result["date"])
        if not 1 <= (day - today).days <= 3 or len(name.split()) < 2:
            return None
        normalize = lambda s: " ".join(s.casefold().split())
        text = normalize(quote)
        if not text or text not in normalize(documents[key]["body"]):
            return None
        date_forms = (day.isoformat(), f"{day.day} de {MONTHS[day.month - 1]}",
                      f"{day.day} {MONTHS[day.month - 1]}")
        if not any(form in text for form in date_forms):
            return None
        name_words = {w for w in re.findall(r"[^\W\d_]+", name.casefold()) if len(w) > 4}
        if not any(w in text for w in name_words):
            return None
        # El nombre generado puede ser una traducción de la fuente.
        return {"name": name, "date": day.isoformat(), "source_id": key, "quote": quote}
    except Exception as exc:
        log.warning("Calendario complementario no disponible: %s", exc)
        return None


def farewell_text(today, calendar=CALENDAR, event=None):
    if event:
        return f"Se acerca {event['name']}. Gracias por acompañarnos. ¡Hasta mañana!"
    try:
        with Path(calendar).open("rb") as stream:
            events = tomllib.load(stream).get("events", [])
    except (OSError, ValueError):
        log.warning("Calendario editorial no disponible")
        return FALLBACK
    for offset in range(1, 4):
        day = today + timedelta(days=offset)
        for event in events:
            if event.get("annual") == day.strftime("%m-%d") or event.get("date") == day.isoformat():
                return f"Se acerca {event['name']}. Gracias por acompañarnos. ¡Hasta mañana!"
    return FALLBACK
