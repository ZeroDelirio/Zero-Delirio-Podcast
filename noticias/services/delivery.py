"""Etiquetas paralingüísticas admitidas por Ming."""
import re

TAGS = ("[Breathing]", "[Cough]", "[Sigh]", "[Laughter]", "[Uhm]",
        "[Surprise-ah]", "[Surprise-oh]", "[Dissatisfaction-hnn]",
        "[Confirmation-en]", "[Question-ei]", "[Question-ah]",
        "[Question-en]", "[Question-oh]", "[Question-huh]")
EMOTIONS = ("高兴", "悲伤", "愤怒", "恐惧", "厌恶", "惊讶", "中性")


def extract_delivery(text, delivery=""):
    """Separa las etiquetas del texto que se verifica como habla."""
    found = [tag for tag in TAGS if tag in text]
    for tag in found:
        text = text.replace(tag, "")
    tag = delivery if delivery in TAGS else next(iter(found), "")
    return re.sub(r"\s+", " ", text).strip(), tag
