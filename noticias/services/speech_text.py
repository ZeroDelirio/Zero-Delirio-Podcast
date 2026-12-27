"""Preparación determinista de texto español para lectura en voz alta."""
from datetime import date
import re
from num2words import num2words

MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio",
          "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def cardinal(n):
    return num2words(int(n), lang="es")


def number_words(value):
    value = value.strip()
    if value[0] in "-+−":
        return ("menos " if value[0] in "-−" else "más ") + number_words(value[1:])
    value = re.sub(r"[ \u00a0\u202f]", "", value)
    if "." in value and "," in value:
        decimal = "." if value.rfind(".") > value.rfind(",") else ","
        grouping = "," if decimal == "." else "."
        integer, fraction = value.rsplit(decimal, 1)
        return cardinal(integer.replace(grouping, "")) + " coma " + " ".join(cardinal(c) for c in fraction)
    # Las agrupaciones de tres cifras admiten punto y coma. Un cero inicial es decimal.
    if re.fullmatch(r"[1-9]\d{0,2}(?:[.,]\d{3})+", value):
        return cardinal(re.sub(r"[.,]", "", value))
    if "," in value:
        integer, fraction = value.rsplit(",", 1)
        integer = integer.replace(".", "")
        return cardinal(integer) + " coma " + " ".join(cardinal(c) for c in fraction)
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", value):
        value = value.replace(".", "")
    elif "." in value:
        integer, fraction = value.split(".", 1)
        return cardinal(integer) + " coma " + " ".join(cardinal(c) for c in fraction)
    return cardinal(value)


def spoken_text(text):
    text = re.sub(r"\bRSF\b", "Fuerzas de Apoyo Rápido", text)
    text = re.sub(r"\bFAR\b", "Fuerzas de Apoyo Rápido", text) if "Fuerzas de Apoyo Rápido" not in text else text
    def iso(match):
        try:
            d = date.fromisoformat(match.group())
            return f"{cardinal(d.day)} de {MONTHS[d.month-1]} de {cardinal(d.year)}"
        except ValueError:
            return match.group()

    # Los códigos alfanuméricos se deletrean antes de convertir números aislados.
    letters = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
        "a", "be", "ce", "de", "e", "efe", "ge", "hache", "i", "jota", "ka",
        "ele", "eme", "ene", "o", "pe", "cu", "erre", "ese", "te", "u", "uve",
        "uve doble", "equis", "ye", "zeta")))
    def code(match):
        parts = re.findall(r"[A-Za-z]+|\d+", match.group())
        return " ".join(" ".join(letters[c.upper()] for c in part) if part.isalpha()
                        else cardinal(part) for part in parts)
    text = re.sub(r"\b[A-Z]{1,6}-\d{1,8}\b", code, text)
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", iso, text)
    number = r"[-+−]?(?:\d{1,3}(?:[., \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
    text = re.sub(r"(?<![\w/])(" + number + r")\s*%", 
                  lambda m: number_words(m[1]) + " por ciento", text)
    text = re.sub(r"(?<![\w/])(" + number + r")\s*(€|euros?\b)",
                  lambda m: number_words(m[1]) + (" euro" if m[1] == "1" else " euros"), text)
    text = re.sub(r"(?<![\w/])(" + number + r")(?![\w/])",
                  lambda m: number_words(m.group()), text)
    return text
