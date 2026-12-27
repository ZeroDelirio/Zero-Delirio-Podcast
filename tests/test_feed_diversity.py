from unittest import TestCase
from unittest.mock import Mock

from noticias.models import Article
from noticias.services.editorial import shortlist
from noticias.services.transitions import topic_links


class DiversityTests(TestCase):
    def test_round_robin_prevents_first_publisher_saturation(self):
        def article(i, publisher):
            return Article(str(i), "", "", "", "", publisher, publisher, f"2026-01-{i:02}", "")
        items = [article(i, "A") for i in range(1, 21)] + [article(21, "B"), article(22, "C")]
        selected = shortlist(items, 5)
        self.assertEqual({a.publisher for a in selected}, {"A", "B", "C"})

    def test_only_same_topic_gets_bridge(self):
        model = Mock()
        model.generate.return_value = {"links": [{"index": "2", "bridge": "Del espacio al laboratorio"}]}
        segments = [{"topic": t, "title": t} for t in ("economy", "science", "science")]
        self.assertEqual(topic_links(model, segments), {2: "Del espacio al laboratorio"})
        self.assertEqual(set(model.generate.call_args.args[1]["pairs"]), {"2"})
