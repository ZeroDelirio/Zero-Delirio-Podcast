"""Notas documentales del episodio a partir del informe periodístico."""
from pathlib import Path
import shutil
import os
import re

from noticias.services.episode_format import clean_title, is_placeholder_title


def market_summary(markets):
    from noticias.services.market_context import market_lines
    return " ".join(line["text"] for line in market_lines(markets, ""))


def concise_summary(text):
    """Conserva la frase principal y evita comparaciones ajenas añadidas al informe."""
    abbreviations = ("EE. UU.", "EE.UU.", "EE. UU", "U.S.", "Sr.", "Sra.", "p. ej.")
    protected = text.strip()
    for abbreviation in abbreviations:
        protected = protected.replace(abbreviation, abbreviation.replace(".", "·"))
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡])", protected, maxsplit=1)
    return sentences[0].replace("·", ".")


def reader_details(story, documents):
    """Añade matices atribuidos que no figuran en el resumen principal."""
    summary = concise_summary(story.get("summary", ""))
    if not summary:
        return "", []
    def words(text):
        return {w for w in re.findall(r"[^\W\d_]+", text.casefold()) if len(w) > 4}
    seen = words(summary)
    indices = {doc.get("id"): i for i, doc in enumerate(documents, 1)}
    details = []
    for note in story.get("source_notes", []):
        statement = (note.get("statement") or "").strip().rstrip(".")
        index = indices.get(note.get("source_id"))
        tokens = words(statement)
        if not index or len(tokens - seen) < 3 or not statement:
            continue
        attribution = note.get("attributed_to") or note.get("source") or "la fuente"
        kind = {"statement": "Declaración", "hypothesis": "Hipótesis"}.get(note.get("kind"), "Contexto")
        details.append(f"{kind} según {attribution} · {statement}. [{index}]")
        seen.update(tokens)
        if len(details) == 3:
            break
    return summary, details


def build_notes(episode, report):
    stories = {s["id"]: s for s in report.get("stories", [])}
    sources = episode.get("sources", {})
    paragraphs = []
    for segment in episode["segments"]:
        story = stories.get(segment["story_id"], {})
        ids = [segment["story_id"]]
        for line in segment["lines"]:
            ids.extend(line.get("source_ids", []))
        ids.extend(segment.get("reader_context", {}).get("source_ids", []))
        ids.extend(note["source_id"] for note in story.get("source_notes", []) if note.get("source_id"))
        documents = []
        seen = set()
        for source_id in ids:
            source = sources.get(source_id)
            if not source and source_id == segment["story_id"] and story:
                source = story
            if not source or not source.get("url") or source["url"] in seen:
                continue
            seen.add(source["url"])
            documents.append(source)
        summary = (market_summary(report.get("markets", [])) if segment["story_id"] == "market_snapshot"
                   else story.get("summary"))
        summary = summary or segment.get("title") or "Noticia sin descripción disponible."
        if segment["story_id"] != "market_snapshot":
            summary = concise_summary(summary)
        markers = " ".join(f"[{i}]" for i in range(1, len(documents) + 1))
        paragraphs.extend([f"{summary} {markers}".strip(), ""])
        if segment["story_id"] != "market_snapshot":
            _, details = reader_details(story, documents)
            if details:
                paragraphs.extend([*details, ""])
            context = segment.get("reader_context", {})
            refs = " ".join(f"[{i}]" for i, doc in enumerate(documents, 1)
                            if doc.get("id") in context.get("source_ids", []))
            if context.get("context"):
                paragraphs.extend([f"Contexto  {context['context']} {refs}".strip(), ""])
            if context.get("relevance"):
                paragraphs.extend([f"Por qué importa  {context['relevance']} {refs}".strip(), ""])
        if documents:
            while paragraphs and not paragraphs[-1]:
                paragraphs.pop()
            paragraphs.append("Fuentes: " + " ".join(
                f"{i}. {source.get('source') or 'Fuente'}" for i, source in enumerate(documents, 1)))
            paragraphs.append("")
    return "\n".join(paragraphs).rstrip() + "\n"


def named_copy(source, target):
    source, target = Path(source), Path(target)
    if source.resolve() == target.resolve():
        return str(target)
    temporary = target.with_suffix(target.suffix + ".tmp")
    shutil.copyfile(source, temporary)
    os.replace(temporary, target)
    return str(target)


def finalize_episode(directory, episode, report, audio, keep_master=True):
    title = clean_title(episode["episode_title"])
    if not title or is_placeholder_title(title):
        raise ValueError("Título de episodio vacío o marcador de posición")
    directory = Path(directory).resolve()
    audio = dict(audio)
    if keep_master:
        audio["master"] = named_copy(audio["master"], directory / f"{title}.wav")
    else:
        audio.pop("master", None)
    audio["mp3"] = named_copy(audio["mp3"], directory / f"{title}.mp3")
    notes = directory / f"{title}.txt"
    temporary = notes.with_suffix(".txt.tmp")
    temporary.write_text(build_notes(episode, report), encoding="utf-8")
    os.replace(temporary, notes)
    audio.update(episode_title=title, notes=str(notes), format_version=3)
    return audio
