"""Cierres diarios del CSI 300 publicados por Sina Finance."""
from datetime import datetime, time
import json
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


class SinaCSIProvider:
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           "CN_MarketData.getKLineData?symbol=sh000300&scale=240&ma=no&datalen=30")

    def __init__(self, timeout):
        self.timeout = timeout

    def fetch(self, index, now):
        request = Request(self.url, headers={"User-Agent": "Mozilla/5.0",
                                             "Referer": "https://finance.sina.com.cn/"})
        with urlopen(request, timeout=self.timeout) as response:
            rows = json.load(response)
        local = now.astimezone(ZoneInfo("Asia/Shanghai"))
        closes = sorted((r["day"], float(r["close"])) for r in rows
                        if r["day"] < local.date().isoformat() or
                        (r["day"] == local.date().isoformat() and local.time() >= time(15, 5)))
        if len(closes) < 2:
            raise ValueError("Sina no proporcionó dos cierres completos")
        (previous_day, previous), (day, close) = closes[-2:]
        if previous <= 0 or close <= 0 or (local.date() - datetime.fromisoformat(day).date()).days > 7:
            raise ValueError("Cierre CSI 300 inválido o antiguo")
        return {"symbol": index["symbol"], "name": index["name"], "session_date": day,
                "previous_session_date": previous_day, "close": close, "previous_close": previous,
                "change_pct": round((close / previous - 1) * 100, 4), "currency": "CNY",
                "provider": "Sina Finance", "source_url": "https://finance.sina.com.cn/realstock/company/sh000300/nc.shtml",
                "collected_at": now.isoformat(), "price_type": "completed_daily_close"}
