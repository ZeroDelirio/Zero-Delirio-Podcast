"""Seguimiento de valores y causas documentadas de movimientos bursátiles."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import logging
import re

from noticias.schemas import STRING, array_schema, object_schema

log = logging.getLogger(__name__)
DRIVERS_SCHEMA = object_schema({"drivers": array_schema(object_schema({
    "symbol": STRING, "source_id": STRING, "quote": STRING, "reason": STRING
}))})


def summarize_movers(quotes, minimum=4, threshold=0.75):
    valid = [q for q in quotes if isinstance(q.get("change_pct"), (int, float))]
    movers = sorted(valid, key=lambda q: abs(q["change_pct"]), reverse=True)[:3]
    breadth = None
    if len(valid) >= minimum:
        positive = sum(q["change_pct"] > 0 for q in valid) / len(valid)
        negative = sum(q["change_pct"] < 0 for q in valid) / len(valid)
        if max(positive, negative) >= threshold:
            breadth = {"direction": "up" if positive >= threshold else "down",
                       "count": len(valid), "fraction": max(positive, negative)}
    return movers, breadth


def documented_drivers(model, movers, documents):
    if not movers or not documents:
        return {}
    result = model.generate(
        "Identifica causas posibles de los movimientos bursátiles indicados. Usa exclusivamente "
        "las noticias aportadas y solo si relacionan explícitamente el valor con el movimiento "
        "de esa sesión. No infieras causalidad de una coincidencia. Devuelve símbolo, ID de "
        "fuente, cita literal del cuerpo que sustente la relación y una explicación breve en "
        "español, como grupo nominal que complete «Una posible explicación es». Omite valores sin evidencia. La fecha indexed_at es de indexación, no publicación.",
        {"movers": movers, "documents": documents}, DRIVERS_SCHEMA)
    symbols = {m["symbol"]: m for m in movers}
    docs = {d["id"]: d for d in documents}
    drivers = {}
    for entry in result.get("drivers", []):
        symbol, source_id = entry.get("symbol"), entry.get("source_id")
        quote, reason = entry.get("quote", ""), entry.get("reason", "")
        normalize = lambda s: " ".join(s.casefold().split())
        name = symbols.get(symbol, {}).get("name", "") if isinstance(symbol, str) else ""
        mentions_company = isinstance(quote, str) and any(
            token.casefold() in quote.casefold() for token in [name, symbol] if token)
        if (symbol in symbols and mentions_company and source_id in docs and isinstance(quote, str)
                and len(quote.strip()) >= 20 and normalize(quote) in normalize(docs[source_id]["body"])
                and isinstance(reason, str) and reason.strip()):
            drivers[symbol] = {"reason": reason.strip(), "source_id": source_id, "evidence_quote": quote}
    return drivers


def enrich_markets(snapshots, config, provider, now, research=None, model=None):
    """Busca contexto para los índices con movimientos significativos."""
    warnings = []
    threshold = config.get("variation_threshold", 1.0)
    for market in snapshots:
        market["market_sources"] = []
        if abs(market.get("change_pct", 0)) <= threshold or not research or not model:
            continue
        try:
            name = market["name"]
            docs = research.search('"' + name + '" (market OR stocks OR index)', set())
            docs = [d for d in docs if d.get("indexed_at") and
                    abs((date.fromisoformat(d["indexed_at"][:10]) -
                         date.fromisoformat(market["session_date"])).days) <= 1]
            drivers = documented_drivers(model, [market], docs)
            driver = drivers.get(market["symbol"])
            if driver:
                market.update(driver)
                market["market_sources"] = [d for d in docs if d["id"] == driver["source_id"]]
        except Exception as exc:
            warnings.append(f"Causas de {market['symbol']}: {exc}")
    return warnings


def market_lines(markets, narrator, threshold=1.0):
    """Locución por índice, ordenada por magnitud absoluta."""
    lines = []
    for market in sorted(markets, key=lambda m: abs(m.get("change_pct", 0)), reverse=True):
        value = market.get("change_pct", 0)
        if abs(value) <= threshold:
            continue
        verb = "subió" if value > 0 else "cayó"
        pct = f"{abs(value):.2f}".replace(".", ",")
        text = f"El {market['name']} {verb} un {pct} % respecto al cierre anterior."
        ids = ["market:" + market["symbol"]]
        if market.get("reason") and market.get("source_id"):
            text += f" Una posible explicación es {market['reason'].rstrip('.')}."
            ids.append(market["source_id"])
        lines.append({"speaker": narrator, "kind": "fact", "stance": "",
                      "text": text, "source_ids": ids})
    return lines
