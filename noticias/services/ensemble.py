"""Interacciones editoriales distribuidas a lo largo del episodio."""
import logging
from noticias.schemas import STRING, array_schema, object_schema
from noticias.services.speech_text import spoken_text

log = logging.getLogger(__name__)
SCHEMA = object_schema({"exchanges": array_schema(object_schema({
    "index": STRING, "first": STRING, "second": STRING,
    "question": STRING, "reply": STRING, "humor": {"type": "boolean"}
}))})


def add_interactions(segments, speakers, model):
    if len(segments) < 2:
        return ["Se necesitan al menos dos noticias para distribuir las interacciones."]
    allowed = {s["id"] for s in speakers if s["name"].split()[0] in ("Valeria", "Antón", "Paul")}
    ids = {s["id"] for s in speakers}
    if not allowed or len(ids) < 2:
        return ["No hay voces suficientes para las interacciones editoriales."]
    candidates = [{"index": str(i), "title": s["title"], "topic": s.get("topic"),
                   "text": " ".join(l["text"] for l in s["lines"])[:900]}
                  for i, s in enumerate(segments)]
    accepted = []
    for attempt in range(2):
        try:
            result = model.generate(
                "Añade al menos dos intercambios breves en noticias diferentes y separadas. "
                "Elige temas culturales, sociales o ligeros si existen. En cada intercambio "
                "dos voces distintas se llaman por su nombre de forma natural cuando encaje. "
                "Solo las voces de humor_permitido pueden hacer juegos de palabras, dobles sentidos "
                "o comentarios ingeniosos. Incluye al menos uno sutil en el episodio y marca humor "
                "solo si realmente existe. Evita bromear sobre víctimas, guerras, tragedias o salud. "
                "No inventes hechos, opiniones de terceros ni citas. Usa first y second como IDs. "
                "Los intercambios se colocarán después de la noticia indicada. Evita relleno.",
                {"stories": candidates, "speakers": speakers, "humor_permitido": sorted(allowed)},
                SCHEMA)
            proposed = []
            used = set()
            for e in result.get("exchanges", []):
                try:
                    i = int(e["index"])
                    a, b = e["first"], e["second"]
                    q, r = e["question"].strip(), e["reply"].strip()
                    humor = e.get("humor") is True
                    if (not 0 <= i < len(segments) or i in used or a not in ids or b not in ids
                            or a == b or not q or not r or len(q) > 250 or len(r) > 250
                            or (humor and not ({a, b} & allowed))):
                        continue
                    existing = {line["speaker"] for line in segments[i]["lines"]}
                    if len(existing | {a, b}) > 2:
                        continue
                    used.add(i)
                    proposed.append((i, a, b, q, r, humor))
                except (KeyError, TypeError, ValueError):
                    continue
            if len(proposed) > len(accepted) or any(x[-1] for x in proposed):
                accepted = proposed
            if len(accepted) >= 2 and any(x[-1] for x in accepted):
                break
        except Exception as exc:
            log.warning("Interacciones no disponibles: %s", exc)
    if len(accepted) < 2 or not any(x[-1] for x in accepted):
        return ["No se alcanzaron las interacciones y el humor requeridos; revisar el guion antes de publicar."]
    for i, a, b, q, r, humor in accepted:
        for speaker, text in ((a, q), (b, r)):
            segments[i]["lines"].append({"speaker": speaker, "text": text,
                "spoken_text": spoken_text(text), "kind": "humor" if humor and speaker in allowed else "question",
                "source_ids": [], "stance": ""})
    return []
