from datetime import date
from unittest import TestCase
from unittest.mock import Mock

from noticias.services.episode_notes import build_notes
from noticias.services.farewell import farewell_text
from noticias.services.market_context import documented_drivers, market_lines, summarize_movers
from noticias.services.news_order import order_news


class EditorialRefinementsTests(TestCase):
    def test_sources_immediately_after_news(self):
        episode = {"segments": [{"story_id": "a", "lines": []}],
                   "sources": {"a": {"id": "a", "source": "Reuters", "url": "https://example.org/a"}}}
        report = {"stories": [{"id": "a", "summary": "Una noticia."}]}
        self.assertEqual(build_notes(episode, report), "Una noticia. [1]\nFuentes: 1. Reuters\n")

    def test_conflict_precedes_markets_even_if_topic_economy(self):
        model = Mock()
        model.generate.return_value = {"items": [{"id": "N1", "block": "economy"},
                                                 {"id": "N2", "block": "conflict"}]}
        items = [{"id": str(i), "title": "", "summary": "", "topic": "economy"} for i in range(2)]
        self.assertEqual([x["id"] for x in order_news(items, model)], ["1", "0"])

    def test_market_breadth_and_top_three(self):
        quotes = [{"symbol": str(i), "name": str(i), "change_pct": v}
                  for i, v in enumerate([1, -8, 3, 5, 2])]
        movers, breadth = summarize_movers(quotes)
        self.assertEqual([x["change_pct"] for x in movers], [-8, 5, 3])
        self.assertEqual(breadth["direction"], "up")
        lines = market_lines([{"symbol": "X", "name": "Índice", "change_pct": -1},
                              {"symbol": "Y", "name": "Otro", "change_pct": 2}], "Inter_2")
        self.assertEqual(len(lines), 1)
        self.assertIn("2,00 %", lines[0]["text"])
        self.assertEqual(lines[0]["speaker"], "Inter_2")

    def test_rejects_unverifiable_driver(self):
        model = Mock()
        model.generate.return_value = {"drivers": [
            {"symbol": "ABC", "source_id": "S1", "quote": "Una cita inexistente de la noticia", "reason": "algo"}]}
        self.assertEqual(documented_drivers(model, [{"symbol": "ABC"}],
                                             [{"id": "S1", "body": "Información diferente"}]), {})

    def test_farewell_calendar_and_fallback(self):
        self.assertIn("San Valentín", farewell_text(date(2026, 2, 13)))
        self.assertIn("notas del episodio", farewell_text(date(2026, 3, 10)))
