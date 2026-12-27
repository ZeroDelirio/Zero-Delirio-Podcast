"""Perfiles editoriales separados de las voces acústicas."""
from pathlib import Path
import re
import unicodedata


def key(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))


def editorial_profiles(speakers, path):
    text = Path(path).read_text(encoding="utf-8")
    sections = re.split(r"(?m)^# \d+\. (.+)\n", text)
    chapters = {key(sections[i].strip()): sections[i+1] for i in range(1, len(sections)-1, 2)}
    collective = chapters.get("dinamica colectiva del grupo", "")[:700]
    profiles = []
    for speaker in speakers:
        chapter = chapters.get(key(speaker["name"]))
        if chapter is None:
            raise ValueError(f"Falta la ficha editorial de {speaker['name']} en {path}")
        sections = re.split(r"(?m)^## (.+)\n", chapter)
        useful = [sections[i+1].strip() for i in range(1, len(sections)-1, 2)
                  if sections[i] in ("Cultura y mirada del mundo", "Personalidad actual",
                      "Forma de comunicarse", "Relaciones con sus compañeros", "Límites de interpretación")]
        profiles.append({"id": speaker["id"], "name": speaker["name"],
                         "personality": "\n".join(part[:550] for part in useful) + "\n" + collective})
    return profiles
