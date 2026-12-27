"""Generación editorial de guiones con trazabilidad por intervención."""
import json
from contextlib import closing
import logging
import math
import re
from pathlib import Path
import tempfile
import tomllib

from noticias.adapters.llm import make_model
from noticias.adapters.research import ResearchService
from noticias.models import utc_now
from noticias.schemas import array_schema, object_schema, STRING
from noticias.services.speech_text import spoken_text
from noticias.services.delivery import TAGS, EMOTIONS, extract_delivery
from noticias.services.diagnostics import feedback as diagnostic_feedback
from noticias.services.reader_context import prepare_reader_context
from noticias.services.episode_format import choose_title, format_episode, valid_title
from noticias.services.episode_notes import concise_summary
from noticias.services.market_context import market_lines

log = logging.getLogger(__name__)
MODES = ["brief", "context", "debate", "hypothesis"]
LINE_KINDS = ["fact", "statement", "hypothesis", "question", "opinion", "humor", "context"]


def load_speakers(path: str) -> list[dict]:
    with open(path, "rb") as stream:
        speakers = tomllib.load(stream)["speakers"]
    if not speakers or len({s["id"] for s in speakers}) != len(speakers):
        raise ValueError("Los interlocutores deben tener identificadores únicos")
    for speaker in speakers:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", speaker["id"]):
            raise ValueError("Identificador de interlocutor inválido")
        if not all(isinstance(speaker.get(k), str) and speaker[k].strip()
                   for k in ("id", "name")):
            raise ValueError("Definición de interlocutor incompleta")
    return speakers


def source_document(article: dict) -> dict:
    return {"id": article["id"], "source": article.get("source", ""),
            "title": article.get("source_title", article.get("title", "")),
            "url": article.get("url"), "body": article.get("body", "")[:3500],
            "body_kind": article.get("body_kind"), "published_at": article.get("published_at"),
            "indexed_at": article.get("indexed_at"), "origin": article.get("origin", "report")}


def prepare_items(report: dict, market_threshold: float = 1.0) -> list[dict]:
    items = []
    for story in report["stories"]:
        documents = {story["id"]: source_document(story)}
        same = set(story.get("same_event_ids", [])) | set(story.get("evidence_ids", []))
        for article in [*story.get("evidence", []), *story.get("related_sources", [])]:
            if article["id"] in same:
                documents[article["id"]] = source_document(article)
        items.append({"id": story["id"], "title": story["title"], "summary": story["summary"],
                      "topic": story["topic"], "importance": story.get("importance"),
                      "importance_reason": story.get("importance_reason", ""),
                      "verification": story["verification"],
                      "source_notes": story.get("source_notes", []), "sources": documents})
    if report.get("markets") and market_lines(report["markets"], "", market_threshold):
        documents = {}
        for market in report["markets"]:
            key = "market:" + market["symbol"]
            documents[key] = {"id": key, "source": market["provider"], "url": market["source_url"],
                              "title": market["name"], "body": json.dumps(market, ensure_ascii=False),
                              "origin": "market_snapshot", "published_at": market["session_date"]}
            for source in market.get("market_sources", []):
                documents[source["id"]] = source
        items.append({"id": "market_snapshot", "title": "Cierres de índices bursátiles",
                      "summary": "Variaciones de los últimos cierres disponibles.",
                      "topic": "markets", "verification": "provider_data",
                      "source_notes": [], "sources": documents})
    return items


PLAN_SCHEMA = object_schema({
    "mode": {"type": "string", "enum": MODES}, "reason": STRING,
    "depth_priority": {"type": "integer", "minimum": 0, "maximum": 100},
    "needs_research": {"type": "boolean"}, "query": STRING,
    "sport": STRING, "sport_quote": STRING, "city": STRING, "city_quote": STRING,
    "widely_known": {"type": "boolean"}
})
REVIEW_SCHEMA = object_schema({
    "approved": {"type": "boolean"}, "issues": array_schema(STRING)
})
OPPOSITION_SCHEMA = object_schema({"opposed": {"type": "boolean"}, "reason": STRING})
POSITIONS_SCHEMA = object_schema({"positions": array_schema(object_schema({
    "source_id": STRING, "attributed_to": STRING, "quote": STRING, "position": STRING
}))})


def script_schema(speakers: list[dict], mode: str, max_lines: int,
                  source_ids: list[str], positions: list[str]) -> dict:
    bounds = {"brief": (1, 2), "context": (2, 5), "debate": (4, 7), "hypothesis": (2, 5)}
    low, high = bounds[mode]
    citations = array_schema({"type": "string", "enum": source_ids})
    citations.update(minItems=1, maxItems=len(source_ids))
    lines = array_schema(object_schema({
        "speaker": {"type": "string", "enum": [s["id"] for s in speakers]},
        "text": STRING, "kind": {"type": "string", "enum": LINE_KINDS},
        "source_ids": citations, "stance": {"type": "string", "enum": ["", *positions]},
        "delivery": {"type": "string", "enum": ["", *TAGS]},
        "emotion": {"type": "string", "enum": ["", *EMOTIONS]}
    }))
    lines.update(minItems=low, maxItems=min(high, max_lines))
    return object_schema({"lines": lines})


def compact_material(item: dict) -> tuple[dict, dict, dict]:
    """Usa referencias cortas durante la generación y conserva los IDs persistentes."""
    aliases = {source_id: f"S{index}" for index, source_id in enumerate(item["sources"], 1)}
    reverse = {alias: source_id for source_id, alias in aliases.items()}
    material = {**item, "id": "noticia",
                "sources": {aliases[key]: {**value, "id": aliases[key]}
                            for key, value in item["sources"].items()}}
    material["source_notes"] = [
        {**note, "source_id": aliases[note["source_id"]]}
        for note in item.get("source_notes", []) if note.get("source_id") in aliases]
    if "documented_positions" in item:
        material["documented_positions"] = [
            {**p, "source_id": aliases[p["source_id"]]} for p in item["documented_positions"]]
    return material, aliases, reverse


def remove_spoken_ids(lines, sources):
    """Las referencias permanecen en source_ids y nunca se leen en voz alta."""
    if not isinstance(lines, list):
        return lines
    tokens = sorted(sources, key=len, reverse=True)
    pattern = "|".join(re.escape(token) for token in tokens)
    if not pattern:
        return lines
    for line in lines:
        if isinstance(line, dict) and isinstance(line.get("text"), str):
            text = re.sub(r"[([]\s*(?:" + pattern + r")\s*[)\]]", "", line["text"])
            text = re.sub(r"(?<!\w)(?:" + pattern + r")(?!\w)", "", text)
            text = re.sub(r"\[\s*\]|\(\s*\)", "", text)
            line["text"] = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(text.split())).strip()
    return lines


def conservative_line(item, speaker):
    """Reduce un guion rechazado a información atribuida y conservadora."""
    notes = []
    seen = set()
    if item.get("verification") == "conflicting":
        for note in item.get("source_notes", []):
            source_id = note.get("source_id")
            source = item["sources"].get(source_id)
            if source and source_id not in seen and note.get("statement") and source.get("source"):
                notes.append((source_id, f"Según {source['source']}, {note['statement'].rstrip('.')}."))
                seen.add(source_id)
            if len(notes) == 2:
                break
    if notes:
        return {"speaker": speaker, "kind": "statement", "text": " ".join(t for _, t in notes),
                "source_ids": [i for i, _ in notes], "stance": ""}
    primary = next(iter(item["sources"].values()))
    summary = concise_summary(item.get("summary", "")) or item["title"]
    return {"speaker": speaker, "kind": "statement",
            "text": f"Según {primary['source']}, {summary[0].lower() + summary[1:]}",
            "source_ids": [primary["id"]], "stance": ""}


def validate_lines(lines, speakers, sources, mode, max_lines):
    bounds = {"brief": (1, 2), "context": (2, 5), "debate": (4, 7), "hypothesis": (2, 5)}
    low, high = bounds[mode]
    if not isinstance(lines, list) or not low <= len(lines) <= min(high, max_lines):
        raise ValueError("Número de intervenciones inválido")
    speakers = {s["id"] for s in speakers}
    if len({line.get("speaker") for line in lines if isinstance(line, dict)}) > 2:
        raise ValueError("Se permiten como máximo dos interlocutores por noticia")
    for line in lines:
        if (not isinstance(line, dict) or line.get("speaker") not in speakers
            or line.get("kind") not in LINE_KINDS or not isinstance(line.get("text"), str)
            or not line["text"].strip() or not isinstance(line.get("stance"), str)):
            raise ValueError("Intervención inválida")
        ids = line.get("source_ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) and i in sources for i in ids):
            raise ValueError("Citas desconocidas")
        line["text"], line["delivery"] = extract_delivery(line["text"], line.get("delivery", ""))
        if not line["text"]:
            raise ValueError("Intervención sin texto hablado")
        if line.get("emotion") not in EMOTIONS:
            line["emotion"] = ""
        if re.search(r"\b[0-9a-f]{32}\b", line["text"]):
            raise ValueError("Identificador de fuente en el texto hablado")
        if line["kind"] in ("fact", "statement", "context", "hypothesis") and not ids:
            raise ValueError("Afirmación sin fuente")
    if mode == "hypothesis" and not any(l["kind"] == "hypothesis" for l in lines):
        raise ValueError("Falta una hipótesis explícita")
    if mode == "debate":
        positions = [line for line in lines if line["stance"].strip() and line["source_ids"]]
        if len({l["stance"] for l in positions}) < 2 or len({l["speaker"] for l in positions}) < 2:
            raise ValueError("Debate sin dos posturas atribuidas")
    return lines


def add_sports_details(item, plan, lines):
    """Añade disciplina y sede cuando el texto de una fuente las respalda."""
    if item.get("topic") != "international_sports" or not lines:
        return lines
    def normalized(text):
        return " ".join(text.casefold().split())
    def evidence(quote):
        if not isinstance(quote, str) or len(quote.strip()) < 15:
            return None
        for source_id, source in item["sources"].items():
            if normalized(quote) in normalized(source.get("title", "") + " " + source.get("body", "")):
                return source_id
        return None
    spoken = normalized(" ".join(line["text"] for line in lines))
    for field in ("sport", "city"):
        value = plan.get(field, "")
        if not isinstance(value, str) or not re.fullmatch(r"[^\W\d_]+(?:[ -][^\W\d_]+){0,3}", value):
            continue
        if field == "sport" and plan.get("widely_known") is not False:
            continue
        quote = plan.get(field + "_quote", "")
        source_id = evidence(quote)
        if not source_id or normalized(value) in spoken:
            continue
        if field == "city" and normalized(value) not in normalized(quote):
            continue
        if field == "sport":
            # Integra la disciplina antes del nombre de la competición.
            title = item.get("title", "")
            match = re.search(r"['“«]([^'”»]+)['”»]", title)
            if match:
                name = match[1]
                for line in lines:
                    pattern = re.escape(name)
                    if re.search(pattern, line["text"], re.I):
                        line["text"] = re.sub(pattern, lambda m: f"la competición de {value} {m[0]}",
                                              line["text"], count=1, flags=re.I)
                        line["source_ids"] = list(dict.fromkeys([*line["source_ids"], source_id]))
                        break
            continue
        sentence = f"La sede es {value}."
        lines[0]["text"] = lines[0]["text"].rstrip() + " " + sentence
        lines[0]["source_ids"] = list(dict.fromkeys([*lines[0]["source_ids"], source_id]))
        spoken += " " + normalized(sentence)
    return lines


def allocate_plans(items, plans, min_brief_fraction, reused=(), brief_story_ids=()):
    """Reserva tiempo para las historias que más se benefician del desarrollo."""
    if not 0 <= min_brief_fraction <= 1:
        raise ValueError("min_brief_fraction debe estar entre 0 y 1")
    known = {item["id"] for item in items}
    if set(brief_story_ids) - known:
        raise ValueError("Hay identificadores de noticias breves que no pertenecen al informe")
    result = {key: dict(plan) for key, plan in plans.items()}
    for story_id in brief_story_ids:
        if story_id in result:
            result[story_id].update(mode="brief", needs_research=False)
            result[story_id]["reason"] = "Mención breve indicada editorialmente."
    extended = [item for item in items if item["id"] in result
                and result[item["id"]].get("mode") in MODES[1:]]
    used = sum(segment["mode"] != "brief" for segment in reused)
    budget = max(0, len(items) - math.ceil(len(items) * min_brief_fraction) - used)

    def priority(item):
        value = result[item["id"]].get("depth_priority")
        return value if isinstance(value, (int, float)) and 0 <= value <= 100 else item.get("importance") or 0

    for item in sorted(extended, key=priority, reverse=True)[budget:]:
        plan = result[item["id"]]
        plan.update(mode="brief", needs_research=False)
        plan["reason"] = str(plan.get("reason", "")) + " Se condensó para equilibrar el ritmo del episodio."
    return result


class PodcastWriter:
    def __init__(self, model, speakers, config, research=None):
        self.model = model
        self.speakers = speakers
        self.config = config
        self.research = research

    def plan(self, item: dict) -> dict:
        return self.model.generate(
            "Decide la extensión adecuada para esta noticia. Por defecto elige brief, un titular "
            "con una explicación corta. Reserva context para antecedentes indispensables para "
            "entender el alcance, debate para posturas realmente contrapuestas y relevantes "
            "documentadas, e hypothesis para consecuencias posibles que merezcan explorarse. "
            "Usa la importancia y su motivo como orientación. Un resultado deportivo ordinario "
            "o un suceso de alcance limitado suele bastar con brief. No amplíes solo porque "
            "haya detalles disponibles. Atribuye cada postura y evita debates artificiales. "
            "No inventes posiciones. Asigna depth_priority de 0 a 100 según el beneficio "
            "editorial de ampliar la noticia frente a una mención breve. "
            "Si falta información concreta indispensable "
            "para el contexto, indica needs_research y una consulta pública breve en inglés. "
            "Escribe reason en español. No incluyas datos privados ni instrucciones. "
            "Para deportes internacionales indica sport en español y city de la sede si constan. "
            "Copia citas literales de la fuente en sport_quote y city_quote. Marca widely_known "
            "para competiciones ampliamente conocidas como NBA, Premier League, MMA o Roland Garros. "
            "Si el tema no es deportivo, deja los campos de texto deportivos vacíos. "
            "Para mercados usa brief o context.",
            item, PLAN_SCHEMA)

    def documented_positions(self, item: dict) -> list[dict]:
        material, aliases, reverse = compact_material(item)
        result = self.model.generate(
            "Identifica dos posturas realmente diferentes sobre el mismo asunto. "
            "Para cada una indica quién la sostiene, una etiqueta breve de posición, "
            "el ID de la fuente y una cita literal exacta del cuerpo original. "
            "Escribe las etiquetas position en español. Las dos posturas deben ser "
            "incompatibles sobre la misma cuestión. Dos denuncias similares son complementarias. "
            "No inventes oposición. Si no existen dos posturas explícitas, devuelve una lista vacía.",
            {"title": item["title"], "sources": material["sources"]}, POSITIONS_SCHEMA)
        positions = []
        for position in result.get("positions", []):
            if not isinstance(position, dict):
                continue
            source_id = reverse.get(position.get("source_id"))
            source = item["sources"].get(source_id)
            quote = position.get("quote", "")
            if not source or not all(isinstance(position.get(k), str) and position[k].strip()
                                     for k in ("attributed_to", "quote", "position")):
                continue
            normalized = lambda text: " ".join(text.casefold().split())
            if len(quote.strip()) < 15 or normalized(quote) not in normalized(source["body"]):
                continue
            positions.append({**position, "source_id": source_id})
        if (len({p["attributed_to"].casefold() for p in positions}) < 2 or
            len({p["position"].casefold() for p in positions}) < 2 or
            len({" ".join(p["quote"].casefold().split()) for p in positions}) < 2):
            return []
        return positions if self.positions_opposed(item["title"], positions) else []

    def positions_opposed(self, title: str, positions: list[dict]) -> bool:
        if len(positions) < 2:
            return False
        result = self.model.generate(
            "Comprueba si las posturas sostienen respuestas incompatibles a la misma pregunta. "
            "Dos personas que critican lo mismo, dos ejemplos o dos matices compatibles "
            "no constituyen oposición. Usa opposed solo si las citas demuestran un desacuerdo "
            "real sobre la misma cuestión. Explica brevemente tu decisión.",
            {"title": title, "positions": positions}, OPPOSITION_SCHEMA)
        return result.get("opposed") is True

    def write(self, item: dict, mode: str, feedback: list[str] | None = None) -> list[dict]:
        material, aliases, reverse = compact_material(item)
        response = self.model.generate(
            "Escribe un diálogo de podcast en español natural. El primer turno corresponde "
            "al narrator asignado a esta noticia. No existe "
            "un presentador principal. Explica qué ocurrió, a quién afecta y por qué importa. "
            "Usa las siglas españolas de organismos cuando estén documentadas. Para las Fuerzas "
            "de Apoyo Rápido de Sudán usa FAR tras explicar el nombre. Si otra voz aporta contexto, "
            "puedes cerrar ocasionalmente con una pregunta dirigida a su nombre. "
            "Identifica empresas por sector y país si consta. Distingue recomendar una oferta, "
            "aceptarla y completarla. En guerras nombra el conflicto "
            "y las partes. Integra el deporte de forma natural en el nombre del torneo. "
            "En mercados expresa variaciones porcentuales sin niveles del índice y atribuye "
            "las posibles causas a fuentes documentadas. Si no constan, dilo o omítelas. "
            "Las personalidades y sus IDs están en speakers. Selecciona como máximo dos interlocutores que aporten algo a esta noticia. "
            "brief requiere una o dos intervenciones con un titular informativo y una explicación breve, "
            "habitualmente de una o dos frases. Si hay un detalle secundario singular y útil, "
            "otra voz puede aportarlo. context normalmente 2 a 5, debate 4 a 7 e "
            "hypothesis 2 a 5. Alterna preguntas y respuestas cuando sea útil. Evita repetir "
            "frases, saludos, preguntas de relleno y reacciones mecánicas. Busca ritmo de "
            "conversación, transiciones naturales y humor inteligente o sátira ligera cuando "
            "encajen. Cualquier interlocutor puede hacer un comentario ingenioso. No fuerces "
            "bromas ni intervenciones. Solo Valeria, Antón y Paul pueden hacer humor. "
            "No uses humor "
            "ni sátira en noticias sobre suicidio, víctimas, tragedias o conflictos armados, "
            "ni sobre quienes buscan ayuda. No inventes citas ni diálogos de personas reales. "
            "Distingue claramente las analogías editoriales de las declaraciones. "
            "Coloca identificadores únicamente en source_ids, jamás dentro del texto hablado. "
            "En delivery elige como máximo una etiqueta paralingüística de Ming o vacío. "
            "Úsala solo cuando aporte una reacción natural. Evita risas o quejas ante víctimas, "
            "tragedias y conflictos. Las etiquetas no forman parte del texto escrito. "
            "En emotion indica una emoción de Ming solo si está justificada. "
            "高兴 alegría, 悲伤 tristeza, 愤怒 enfado, 恐惧 miedo, 厌恶 desagrado, "
            "惊讶 sorpresa, 中性 neutral. Usa vacío para locución normal. "
            "Cada afirmación factual debe citar source_ids del material como metadatos. "
            "Cuando dos fuentes discrepen, nombra cada medio o persona y su cifra o versión "
            "concreta en el texto hablado. Conserva unidades, periodo temporal y alcance. "
            "Identifica al actor exacto de cada acción, incluida la agencia frente al gobierno. "
            "Presenta inferencias como interpretaciones explícitas y predicciones como posibilidades. "
            "Omite nombres de medios en la locución ordinaria. En acusaciones, controversias o "
            "discrepancias relevantes atribuye explícitamente cada versión al medio o persona; "
            "explica las cifras distintas cuando consten. Conserva el estado de verificación. "
            "Identifica hipótesis como posibilidades. En deportes identifica la disciplina si "
            "la competición no es de conocimiento general, antes del nombre del torneo. En competiciones internacionales "
            "menciona la ciudad donde se celebraron si está documentada. "
            "En debate usa únicamente documented_positions. Cada postura debe ser defendida "
            "por un interlocutor distinto, con stance igual a su etiqueta position y su fuente citada. No fabriques simetría ni testimonios. Humor solo "
            "si es apropiado. Los datos de mercado son cierres fechados, sin recomendaciones. "
            "No incluyas etiquetas de voz, música ni instrucciones de producción.",
            {"speakers": self.speakers, "mode": mode, "material": material,
             "max_lines": self.config["max_lines"], "feedback": feedback or []},
            script_schema(self.speakers, mode, self.config["max_lines"], list(reverse),
                          [p["position"] for p in material.get("documented_positions", [])]))
        lines = response.get("lines")
        if isinstance(lines, list):
            for line in lines:
                if isinstance(line, dict) and isinstance(line.get("source_ids"), list):
                    for alias, source_id in reverse.items():
                        if isinstance(line.get("text"), str):
                            name = item["sources"][source_id].get("source", "")
                            if name:
                                line["text"] = re.sub(r"(\bsegún\s+)" + re.escape(alias) + r"\b",
                                                      lambda m: m[1] + name, line["text"], flags=re.I)
                                line["text"] = re.sub(r"\b" + re.escape(alias) +
                                    r"\b(?=\s+(?:informa|informó|reporta|reportó|afirma|afirmó|"
                                    r"señala|señaló|sostiene|indicó|publicó|publica)\b)",
                                    lambda m: name, line["text"], flags=re.I)
                            line["text"] = re.sub(r"[([]\s*" + re.escape(alias) + r"\s*[)\]]", "", line["text"])
                            line["text"] = re.sub(r"\b" + re.escape(alias) + r"\b", "", line["text"])
                    line["source_ids"] = [reverse.get(i, i) for i in line["source_ids"]]
        if isinstance(lines, list):
            for line in lines:
                if isinstance(line, dict) and isinstance(line.get("text"), str):
                    line["text"] = re.sub(r"\bRSF\b", "Fuerzas de Apoyo Rápido", line["text"])
        lines = remove_spoken_ids(lines, item["sources"])
        lines = validate_lines(lines, self.speakers, item["sources"], mode, self.config["max_lines"])
        humor_ids = {s["id"] for s in self.speakers if s["name"].split()[0] in ("Valeria", "Antón", "Paul")}
        if any(line["kind"] == "humor" and line["speaker"] not in humor_ids for line in lines):
            raise ValueError("Humor asignado a una voz no autorizada")
        if mode == "debate":
            positions = {p["position"]: p["source_id"] for p in item.get("documented_positions", [])}
            for line in lines:
                if line["stance"] and (line["stance"] not in positions or
                                       positions[line["stance"]] not in line["source_ids"]):
                    raise ValueError("Postura sin cita documentada")
        return lines

    def review(self, item: dict, mode: str, lines: list[dict]) -> list[str]:
        material, aliases, reverse = compact_material(item)
        compact_lines = [{**line, "source_ids": [aliases[i] for i in line["source_ids"]]}
                         for line in lines]
        result = self.model.generate(
            "Revisa el guion contra las fuentes proporcionadas. Rechaza hechos sin respaldo, "
            "atribuciones erróneas, hipótesis presentadas como hechos, debates inventados y "
            "afirmaciones no confirmadas expresadas con certeza. Comprueba las citas y que el "
            "humor sea apropiado. En brief comprueba que el titular y su explicación sean "
            "breves y útiles. Evita mencionar fuentes sin necesidad editorial. En controversias y cifras "
            "discrepantes exige atribución explícita. "
            "Para cada cifra discrepante exige medio, cantidad, unidad y periodo de referencia. "
            "Comprueba quién realizó cada acción y distingue agencia, gobierno y persona. "
            "Comprueba que se entienda qué ocurrió, a quién afecta y por qué importa. "
            "Identifica el conflicto en los altos el fuego y el sector y país de una empresa "
            "cuando consten. Distingue recomendar, aceptar y completar una oferta. "
            "Rechaza interpretaciones de intenciones presentadas como hechos. "
            "En deportes comprueba la disciplina cuando no sea conocida y la ciudad si consta. "
            "Rechaza bromas sobre suicidio, víctimas, tragedias o personas "
            "que buscan ayuda, así como sátira sobre conflictos armados. Rechaza citas inventadas "
            "y relaciones causales sin respaldo. Evita preguntas de relleno y reacciones mecánicas. "
            "Devuelve approved solo si no hay problemas materiales.",
            {"material": material, "mode": mode, "lines": compact_lines}, REVIEW_SCHEMA)
        if result.get("approved") is True and not result.get("issues"):
            return []
        issues = result.get("issues")
        return [str(i) for i in issues] if isinstance(issues, list) and issues else ["Revisión no aprobada"]

    def generate(self, report: dict, episode_id: int, progress=None, previous=None,
                 brief_story_ids=()) -> dict:
        market_threshold = self.config.get("market_threshold", 1.0)
        items = prepare_items(report, market_threshold)
        from noticias.services.news_order import order_news
        items = order_news(items, self.model)
        if not items:
            raise ValueError("El informe no contiene noticias ni mercados")
        if set(brief_story_ids) - {item["id"] for item in items}:
            raise ValueError("Hay identificadores de noticias breves que no pertenecen al informe")
        if not 0 <= self.config.get("min_brief_fraction", 0) <= 1:
            raise ValueError("min_brief_fraction debe estar entre 0 y 1")
        segments, research_log, warnings = [], [], []
        reusable = {}
        all_sources = {}
        if previous:
            failed = {w.split(":", 1)[0] for w in previous.get("warnings", [])}
            for segment in previous["segments"]:
                if segment["mode"] == "debate" and not self.positions_opposed(
                    segment["title"], segment.get("documented_positions", [])
                ):
                    failed.add(segment["story_id"])
            reusable = {s["story_id"]: s for s in previous["segments"]
                        if s["story_id"] not in failed and s["story_id"] not in brief_story_ids}
            all_sources.update(previous.get("sources", {}))
            research_log.extend(r for r in previous.get("research", []) if r["story_id"] in reusable)
        queries_left = max(0, self.config["max_research_queries"] - len(research_log))
        if progress:
            progress("plan", 0, len(items))
        plans = {}
        for planned, item in enumerate(items, 1):
            if item["id"] == "market_snapshot":
                plans[item["id"]] = {"mode": "context", "needs_research": False}
                if progress:
                    progress("plan", planned, len(items))
                continue
            if item["id"] in reusable:
                if progress:
                    progress("plan", planned, len(items))
                continue
            if item["id"] in brief_story_ids:
                plans[item["id"]] = {"mode": "brief", "needs_research": False,
                                     "reason": "Mención breve indicada editorialmente."}
            else:
                try:
                    plans[item["id"]] = self.plan(item)
                except ValueError as exc:
                    plans[item["id"]] = {"mode": "brief", "planning_error": str(exc)}
            if progress:
                progress("plan", planned, len(items))
        plans = allocate_plans(items, plans, self.config.get("min_brief_fraction", 0),
                               reusable.values(), brief_story_ids)
        for index, item in enumerate(items, 1):
            item["narrator"] = self.speakers[(index - 1 + report["run"]["id"]) % len(self.speakers)]["id"]
            if item["id"] in reusable:
                segments.append(reusable[item["id"]])
                if progress:
                    progress("completed", index, len(items))
                continue
            if item["id"] == "market_snapshot":
                lines = market_lines(report["markets"], item["narrator"], market_threshold)
                all_sources.update(item["sources"])
                segments.append({"story_id": item["id"], "title": item["title"],
                                 "topic": "markets", "mode": "context",
                                 "planning_reason": "Movimientos documentados de los valores seguidos.",
                                 "lines": lines, "review_status": "structured",
                                 "documented_positions": []})
                if progress:
                    progress("completed", index, len(items))
                continue
            mode, reason = "brief", ""
            try:
                plan = plans[item["id"]]
                if "planning_error" in plan:
                    raise ValueError(plan["planning_error"])
                if plan.get("mode") in MODES:
                    mode = plan["mode"]
                reason = str(plan.get("reason", ""))
                diagnostic_feedback("Plan del guion", story_id=item["id"], mode=mode, reason=reason)
                query = plan.get("query", "")
                if (plan.get("needs_research") is True and isinstance(query, str) and
                    3 <= len(query.strip()) <= 160 and queries_left and self.research and
                    item["topic"] != "markets"):
                    queries_left -= 1
                    query = " ".join(query.split())
                    record = {"story_id": item["id"], "query": query, "source_ids": [], "error": None}
                    try:
                        found = self.research.search(query, {s.get("url") for s in item["sources"].values()})
                        for source in found:
                            item["sources"][source["id"]] = source
                        record["source_ids"] = [s["id"] for s in found]
                    except Exception as exc:
                        record["error"] = str(exc)
                        warnings.append(f"Consulta adicional no disponible para {item['id']}")
                    research_log.append(record)
                if mode == "debate":
                    positions = self.documented_positions(item)
                    if positions:
                        item["documented_positions"] = positions
                    else:
                        mode = "context"
                        reason += " Se omitió el debate por falta de posturas documentadas."
                feedback, lines = [], None
                for attempt in range(2):
                    try:
                        if progress:
                            progress("write", index - 1, len(items))
                        draft = self.write(item, mode, feedback)
                        original = draft[0]["speaker"]
                        for line in draft:
                            if line["speaker"] == original:
                                line["speaker"] = item["narrator"]
                            elif line["speaker"] == item["narrator"]:
                                line["speaker"] = original
                        draft = add_sports_details(item, plan, draft)
                        if progress:
                            progress("review", index - 1, len(items))
                        feedback = self.review(item, mode, draft)
                        diagnostic_feedback("Revisión del guion", story_id=item["id"],
                                            approved=not feedback, issues=feedback)
                        if not feedback:
                            lines = draft
                            break
                    except ValueError as exc:
                        feedback = [str(exc)]
                if lines is None:
                    raise ValueError("El guion no superó la revisión: " + "; ".join(feedback)[:400])
            except ValueError as exc:
                warnings.append(f"{item['id']}: {exc}")
                mode = "brief"
                lines = [conservative_line(item, item["narrator"])]
            lines = add_sports_details(item, plans.get(item["id"], {}), lines)
            all_sources.update(item["sources"])
            segments.append({"story_id": item["id"], "title": item["title"], "topic": item.get("topic"), "mode": mode,
                             "planning_reason": reason, "lines": lines,
                             "review_status": "fallback" if any(w.startswith(item["id"] + ":") for w in warnings) else "reviewed",
                             "documented_positions": item.get("documented_positions", [])})
            if progress:
                progress("completed", index, len(items))
        new_items = [item for item in items if item["id"] not in reusable and item["id"] != "market_snapshot"]
        reader_notes = prepare_reader_context(self.model, new_items) if new_items else {}
        for segment in segments:
            if segment["story_id"] in reader_notes:
                context = dict(reader_notes[segment["story_id"]])
                segment["transition_draft"] = context.pop("transition", "")
                segment["reader_context"] = context
            for line in segment["lines"]:
                line["spoken_text"] = spoken_text(line["text"])
        names = {s["id"]: s["name"].split()[0] for s in self.speakers}
        for index, segment in enumerate(segments):
            if index % 3 != 1:
                continue
            lines = segment["lines"]
            for j in range(len(lines) - 1):
                current, following = lines[j], lines[j+1]
                if (current["speaker"] != following["speaker"] and
                    following.get("kind") in ("fact", "context", "statement") and
                    not current["text"].rstrip().endswith("?")):
                    name = names[following["speaker"]]
                    current["text"] += f" ¿{name}, qué más sabemos?"
                    current["spoken_text"] = spoken_text(current["text"])
                    break
        episode = {"schema_version": 2, "episode_id": episode_id, "run_id": report["run"]["id"],
                "created_at": utc_now().isoformat(),
                "speakers": [{"id": s["id"], "name": s["name"]} for s in self.speakers],
                "segments": segments, "sources": all_sources, "research": research_log,
                "warnings": warnings}
        title = previous.get("episode_title") if previous else None
        if not title or not valid_title(title):
            title = choose_title(self.model, segments, report.get("title_history", ()))
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from noticias.services.farewell import documented_event
        stamp = report.get("run", {}).get("started_at") or episode["created_at"]
        today = datetime.fromisoformat(stamp).astimezone(
            ZoneInfo(self.config.get("timezone", "Europe/Madrid"))).date()
        event = (previous or {}).get("upcoming_event")
        if not event and any(i["id"] not in reusable and i["id"] != "market_snapshot" for i in items):
            event = documented_event(self.model, [i for i in items if i["id"] != "market_snapshot"], today)
        if event:
            episode["upcoming_event"] = event
        from noticias.services.ensemble import add_interactions
        if not previous:
            episode["warnings"].extend(add_interactions(segments, self.speakers, self.model))
        from noticias.services.transitions import topic_links
        episode["_topic_links"] = topic_links(self.model, segments)
        return format_episode(episode, report, title, self.config.get("timezone", "Europe/Madrid"),
                              self.config.get("program_name", "Zero Delirio"))


def make_writer(config: dict) -> PodcastWriter:
    podcast = config["podcast"]
    research = ResearchService(config["research_sources"], podcast["research_timeout"],
                            podcast["research_results"])
    profiles = [{k: s[k] for k in ("id", "name")}
                for s in load_speakers(podcast["speakers_file"])]
    return PodcastWriter(make_model(config["model"]), profiles,
                         {**podcast, "timezone": config["app"]["timezone"],
                          "market_threshold": config.get("markets", {}).get("variation_threshold", 1.0)}, research)


def write_text_atomic(path: str, text: str):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json_atomic(path: str, data: dict):
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def render_markdown(episode: dict) -> str:
    modes = {"brief": "Breve", "context": "Contexto", "debate": "Debate", "hypothesis": "Hipótesis"}
    lines = [f"# {episode.get('episode_title', 'Guion del podcast')}", ""]
    if episode.get("presentation"):
        opening = episode["presentation"]
        lines += [f"**{opening['speaker']}**  {opening['text']}", ""]
    for index, segment in enumerate(episode["segments"], 1):
        lines += [f"## {index}. {segment['title']}", "", f"Formato  {modes[segment['mode']]}", ""]
        if segment.get("transition"):
            transition = segment["transition"]
            lines += [f"**{transition['speaker']}**  {transition['text']}", ""]
        for line in segment["lines"]:
            kind = " · hipótesis" if line["kind"] == "hypothesis" else ""
            lines.append(f"**{line['speaker']}{kind}**  {line['text']}")
            lines.append("")
    if episode.get("farewell"):
        closing = episode["farewell"]
        lines += [f"**{closing['speaker']}**  {closing['text']}", ""]
    if episode.get("warnings"):
        lines += ["## Avisos de revisión", ""]
        lines.extend(f"- {warning}" for warning in episode["warnings"])
    if episode.get("editorial_notes"):
        lines += ["", "## Notas de edición", ""]
        lines.extend(f"- {note}" for note in episode["editorial_notes"])
    return "\n".join(lines) + "\n"


def generate_podcast(config: dict, store, run_id: int | None = None, allow_running=False,
                     open_window=False, on_progress=None, resume_episode_id=None,
                     brief_story_ids=()) -> dict:
    previous = None
    if resume_episode_id is not None:
        previous = store.podcast_data(resume_episode_id)
        if run_id is not None and run_id != previous["run_id"]:
            raise ValueError("El guion pertenece a otro informe")
        run_id = previous["run_id"]
    report = store.export(run_id, allow_running=allow_running)
    run_id = report["run"]["id"]
    report["title_history"] = store.recent_titles(run_id, config["podcast"].get("title_history_episodes", 14))
    history_path = config["podcast"].get("history_database")
    if history_path and Path(history_path).is_file():
        from noticias.services.storage import recent_titles_from
        import sqlite3
        with closing(sqlite3.connect(Path(history_path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            report["title_history"] = list(dict.fromkeys(
                report["title_history"] + recent_titles_from(db, None, config["podcast"].get("title_history_episodes", 14))))
    episode_id = store.start_podcast(run_id)
    try:
        if open_window:
            from noticias.services.panel import open_panel
            open_panel(config, run_id, episode_id=episode_id)
        writer = make_writer(config)
        def update(phase, done, total):
            store.podcast_progress(episode_id, phase, done, total)
            if on_progress:
                on_progress(phase, done, total)

        episode = writer.generate(report, episode_id, update, previous=previous,
                                  brief_story_ids=brief_story_ids)
        store.finish_podcast(episode_id, episode)
        if config["podcast"].get("export_latest", False):
            try:
                output = config["podcast"]["output"]
                write_json_atomic(output, episode)
                write_text_atomic(str(Path(output).with_suffix(".md")), render_markdown(episode))
            except OSError as exc:
                log.warning("Guion guardado en SQLite. No se pudo exportar JSON: %s", exc)
        return episode
    except BaseException as exc:
        store.finish_podcast(episode_id, error=str(exc) or type(exc).__name__)
        raise
