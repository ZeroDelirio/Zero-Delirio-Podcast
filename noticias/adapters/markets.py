"""Cierres diarios de índices. El proveedor es sustituible y puede no estar disponible."""
from datetime import datetime, timezone
import json
import math
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


def parse_chart(payload: dict, index: dict, now: datetime) -> dict:
    chart = payload["chart"]
    if chart.get("error") or not chart.get("result"):
        raise ValueError("El proveedor no devolvió datos")
    result = chart["result"][0]
    meta = result["meta"]
    zone = ZoneInfo(meta["exchangeTimezoneName"])
    period = meta.get("currentTradingPeriod", {}).get("regular", {})
    start, end = period.get("start"), period.get("end")
    timestamps = result.get("timestamp") or []
    closes = result["indicators"]["quote"][0]["close"]
    sessions = []
    for stamp, close in zip(timestamps, closes):
        if close is None or not math.isfinite(close) or close <= 0 or stamp > now.timestamp():
            continue
        session = datetime.fromtimestamp(stamp, zone).date()
        if start is not None and end is not None:
            current_day = datetime.fromtimestamp(start, zone).date()
            if session == current_day and now.timestamp() < end:
                continue
        elif session >= now.astimezone(zone).date():
            continue
        sessions.append((session, float(close)))
    sessions = sorted(dict(sessions).items())
    if len(sessions) < 2:
        raise ValueError("No hay dos cierres completos disponibles")
    (previous_date, previous), (day, close) = sessions[-2:]
    if (now.astimezone(zone).date() - day).days > 7:
        raise ValueError("Último cierre demasiado antiguo")
    return {"symbol": index["symbol"], "name": index["name"], "session_date": day.isoformat(),
            "previous_session_date": previous_date.isoformat(), "close": round(close, 4),
            "previous_close": round(previous, 4), "change_pct": round((close / previous - 1) * 100, 4),
            "currency": meta.get("currency"), "provider": "Yahoo Finance chart",
            "source_url": "https://finance.yahoo.com/quote/" + quote(index["symbol"], safe="") + "/",
            "collected_at": now.isoformat(), "price_type": "completed_daily_close"}


class YahooChartProvider:
    def __init__(self, timeout: int):
        self.timeout = timeout

    def fetch(self, index: dict, now: datetime) -> dict:
        url = ("https://query1.finance.yahoo.com/v8/finance/chart/" +
               quote(index["symbol"], safe="") + "?interval=1d&range=1mo")
        request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(request, timeout=self.timeout) as response:
            payload = json.load(response)
        return parse_chart(payload, index, now)


def make_market_provider(config: dict):
    if config["provider"] == "yahoo_chart":
        return RoutedMarketProvider(config["timeout"])
    raise ValueError("Proveedor de mercados desconocido")


class RoutedMarketProvider:
    def __init__(self, timeout):
        from noticias.adapters.market_sina import SinaCSIProvider
        self.yahoo = YahooChartProvider(timeout)
        self.sina = SinaCSIProvider(timeout)

    def fetch(self, index, now):
        if index["symbol"] == "000300.SS":
            return self.sina.fetch(index, now)
        return self.yahoo.fetch(index, now)
