"""Enlaces breves entre noticias consecutivas del mismo tema."""
from noticias.schemas import STRING, array_schema, object_schema
from noticias.services.diagnostics import feedback

SCHEMA = object_schema({"links": array_schema(object_schema({"index": STRING, "bridge": STRING}))})


def topic_links(model, segments):
    pairs = {}
    for i in range(1, len(segments)):
        previous, current = segments[i-1:i+1]
        if current.get("topic") and current.get("topic") == previous.get("topic"):
            pairs[str(i)] = {"previous": previous["title"], "next": current["title"],
                             "previous_text": " ".join(l["text"] for l in previous.get("lines", []))[:700],
                             "next_text": " ".join(l["text"] for l in current.get("lines", []))[:700]}
    if not pairs:
        return {}
    try:
        response = model.generate(
            "Escribe un puente breve y natural entre cada par de noticias. Busca una idea "
            "común o un contraste real entre los títulos. Devuelve una frase de hasta doce "
            "palabras que conecte ambos sin añadir hechos. Si no existe conexión clara, "
            "devuelve bridge vacío. Evita fórmulas repetidas.",
            {"pairs": pairs}, SCHEMA)
        result = {}
        for link in response.get("links", []):
            index, bridge = link.get("index"), link.get("bridge", "")
            if index in pairs and isinstance(bridge, str) and 1 <= len(bridge.split()) <= 12 and len(bridge) <= 100:
                result[int(index)] = bridge.strip()
        return result
    except Exception as exc:
        feedback("Puentes temáticos no disponibles", error=str(exc))
        return {}
