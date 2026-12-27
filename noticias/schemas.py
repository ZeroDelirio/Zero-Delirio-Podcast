"""Construcción de esquemas JSON para respuestas estructuradas."""
STRING = {"type": "string"}


def object_schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def array_schema(items):
    return {"type": "array", "items": items}
