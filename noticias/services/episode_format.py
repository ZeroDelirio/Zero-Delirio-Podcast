"""Apertura, enlaces, título y notas del episodio."""
from datetime import datetime
import re
from zoneinfo import ZoneInfo

from noticias.services.speech_text import MONTHS, spoken_text
from noticias.schemas import object_schema, STRING

DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
TOPICS = {
    "economy": "Economía", "technology": "Tecnología", "markets": "Mercados",
    "science": "Ciencia", "health": "Salud", "international_sports": "Deportes",
    "international_agreements": "Acuerdos internacionales",
    "international_affairs": "Actualidad internacional", "national_politics": "Política nacional",
    "local": "Actualidad local", "entertainment": "Cultura y entretenimiento",
    "environment": "Medioambiente", "social": "Actualidad social",
}


PLACEHOLDER_TITLES = frozenset({
    "title", "titles", "título", "títulos", "untitled", "sin título",
    "episode title", "título del episodio", "new title", "nuevo título",
    "title here", "título aquí", "placeholder", "sample title",
    "título de ejemplo", "example title", "título", "titulo",
})


def is_placeholder_title(value):
    return isinstance(value, str) and value.strip().casefold() in PLACEHOLDER_TITLES


def clean_title(value):
    if not isinstance(value, str):
        return ""
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", value)
    return " ".join(value.split()).strip(" .-–—")


def valid_title(value):
    return (1 <= len(value.split()) < 20 and len(value) <= 150
            and any(c.isalpha() for c in value) and not is_placeholder_title(value))


def fallback_title(segments):
    titles = [clean_title(s.get("title", "")) for s in segments if s.get("title")]
    for title in titles:
        if valid_title(title):
            return title
    if titles:
        shortened = clean_title(" ".join(titles[0].split()[:19])[:150])
        if valid_title(shortened):
            return shortened
    return "Noticias internacionales"


def title_overlap(left, right):
    stop = {"para", "como", "con", "del", "las", "los", "una", "por", "que", "sobre", "tras"}
    def words(value):
        return {word for word in re.findall(r"[^\W\d_]+", value.casefold())
                if len(word) > 2 and word not in stop}
    a, b = words(left), words(right)
    return len(a & b) / max(1, min(len(a), len(b)))


def choose_title(model, segments, history=()):
    try:
        result = model.generate(
            "Escribe un título informativo basado en las noticias más singulares del día. "
            "Busca detalles inusuales, descubrimientos o hechos sorprendentes aunque tengan poco impacto. "
            "Evita temas y formulaciones ya usados en títulos anteriores. "
            "Usa palabras clave concretas, una frase o dos oraciones conectadas, menos de 20 palabras. "
            "Elige una o dos noticias singulares, identifica el país cuando sea necesario, "
            "sin clickbait ni afirmaciones nuevas. "
            "El título será también un nombre de archivo. Devuelve solo title.",
            {"stories": [{"title": s["title"], "topic": s.get("topic")} for s in segments],
             "previous_titles": list(history)},
            object_schema({"title": STRING}))
        title = clean_title(result.get("title"))
        if valid_title(title) and not any(title_overlap(title, old) >= 0.65 for old in history):
            return title
    except (ValueError, OSError):
        pass
    ordered = sorted(segments, key=lambda s: max(
        (title_overlap(s.get("title", ""), old) for old in history), default=0))
    return fallback_title(ordered)


def spoken_line(speaker, text, kind):
    return {"speaker": speaker, "text": text, "spoken_text": spoken_text(text),
            "kind": kind, "source_ids": [], "stance": ""}


def stable_transitions(episode, links=None):
    links = links or {}
    for index, segment in enumerate(episode["segments"]):
        if not index:
            segment.pop("transition", None)
            continue
        previous = episode["segments"][index-1]
        topic = segment.get("topic")
        if topic != previous.get("topic"):
            text = TOPICS.get(topic, "la actualidad")
        else:
            text = links.get(index) or TOPICS.get(topic, "la actualidad")
        transition = spoken_line(segment["lines"][0]["speaker"], text, "transition")
        segment.pop("transition", None)
        lines = segment.pop("lines")
        segment["transition"] = transition
        segment["lines"] = lines
    return episode


def format_episode(episode, report, title=None, timezone="Europe/Madrid", program="Zero Delirio"):
    """Añade elementos de locución sin introducir afirmaciones periodísticas."""
    stamp = report.get("run", {}).get("started_at") or episode["created_at"]
    day = datetime.fromisoformat(stamp).astimezone(ZoneInfo(timezone))
    segments = episode["segments"]
    stories = {s["id"]: s for s in report.get("stories", [])}
    first = segments[0]["lines"][0]["speaker"]
    last = segments[-1]["lines"][-1]["speaker"]
    episode["episode_title"] = (
        title if isinstance(title, str) and valid_title(title) else fallback_title(segments))
    episode["presentation"] = spoken_line(
        first, f"¡Muy buenos días! ¡Bienvenidos a {program}! Qué alegría acompañaros una mañana más. Hoy es {DAYS[day.weekday()]}, "
               f"{day.day} de {MONTHS[day.month-1]} de {day.year}.", "presentation")
    for segment in segments:
        segment["topic"] = segment.get("topic") or stories.get(segment["story_id"], {}).get("topic")
        segment.pop("transition_draft", None)
    from noticias.services.farewell import farewell_text
    episode["farewell"] = spoken_line(last, farewell_text(day.date(), event=episode.get("upcoming_event")), "farewell")
    episode["schema_version"] = 3
    return stable_transitions(episode, episode.pop("_topic_links", {}))
