"""Orden editorial estable del informativo."""
import re

from noticias.schemas import STRING, array_schema, object_schema
from noticias.services.diagnostics import feedback

BLOCKS = ("europe", "north_america", "central_south_america", "asia", "conflict",
          "science_technology", "economy", "other", "curious")
SCHEMA = object_schema({"items": array_schema(object_schema({
    "id": STRING, "block": {"type": "string", "enum": list(BLOCKS)}
}))})


def order_news(items, model):
    if not items:
        return items
    blocks = {}
    try:
        for start in range(0, len(items) if len(items) > 1 else 0, 8):
            batch = items[start:start+8]
            aliases = {f"N{i}": item for i, item in enumerate(batch, 1)}
            response = model.generate(
                "Ordena noticias por bloque editorial. Clasifica cada ID una sola vez. "
                "Usa curious solo para sucesos curiosos de cierre. Usa science_technology "
                "para ciencia y tecnología, economy para economía y mercados. Para el resto "
                "usa la región principal del suceso. Norteamérica comprende Canadá, Estados Unidos "
                "y México. Centro y Sudamérica incluye el Caribe. Usa other para África, Oceanía "
                "y noticias sin región clara. Usa conflict para noticias sobre guerras o "
                "enfrentamientos armados, antes del bloque de mercados.",
                {"items": [{"id": k, "title": v["title"], "summary": v["summary"],
                            "topic": v["topic"]} for k, v in aliases.items()]}, SCHEMA)
            for entry in response.get("items", []):
                if entry.get("id") in aliases and entry.get("block") in BLOCKS:
                    blocks[aliases[entry["id"]]["id"]] = entry["block"]
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        feedback("Clasificación regional incompleta", error=str(exc))
    def block(item):
        if item["id"] == "market_snapshot":
            return "economy"
        if re.search(
            r"\b(guerra|guerras|alto el fuego|conflicto armado|bombardeos?|invasión|tregua)\b",
            item.get("title", "") + " " + item.get("summary", ""), re.I):
            return "conflict"
        if blocks.get(item["id"]) in ("curious", "conflict"):
            return blocks[item["id"]]
        if item["id"] == "market_snapshot" or item["topic"] in ("economy", "markets"):
            return "economy"
        if item["topic"] in ("science", "technology"):
            return "science_technology"
        return blocks.get(item["id"], "other")
    for item in items:
        item["editorial_block"] = block(item)
    return sorted(items, key=lambda item: BLOCKS.index(item["editorial_block"]))
