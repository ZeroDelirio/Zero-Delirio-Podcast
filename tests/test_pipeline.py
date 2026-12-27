import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noticias.adapters.feeds import canonical_url, extract_body, parse_date, parse_feed, plain
from noticias.models import Article, unit_id
from noticias.services.editorial import Editorial, related_articles, shortlist
from noticias.services.storage import Store

NOW = datetime(2026, 12, 19, 9, tzinfo=timezone.utc)


def article(title, publisher, url, hint="general"):
    return Article(unit_id(url), url, title, "Flood rescue teams arrived in Brazil today.",
                   "feed_excerpt", publisher, publisher, "2026-12-19T08:00:00+00:00",
                   NOW.isoformat(), topic_hint=hint)


class FakeModel:
    def __init__(self, kind="new_event", quote=None):
        self.kind, self.quote = kind, quote

    def generate(self, instruction, data, schema):
        if "importance" in schema["properties"]:
            return {"importance": 82, "reason": "Impacto internacional", "topic": "environment",
                    "development_kind": self.kind, "development_date": "2026-12-19",
                    "development_quote": self.quote or "Flood rescue teams arrived in Brazil today."}
        ids = [data["primary"]["id"], *[a["id"] for a in data["candidates"]]]
        return {"headline": "Equipos de rescate llegan a Brasil", "summary": "Llegaron equipos de rescate.",
                "event_date": "2026-12-19", "status": "corroborated" if len(ids) > 1 else "single_source",
                "reason": "Contraste", "evidence_ids": ids, "same_event_ids": ids,
                "information_origin": "Medios consultados", "origin_urls": [],
                "central_claim": "Llegaron equipos de rescate.",
                "source_notes": [{"source_id": i, "kind": "statement", "attributed_to": "Medio",
                                  "statement": "Llegaron equipos de rescate."} for i in ids]}


class FeedTests(unittest.TestCase):
    def test_canonical_and_dates(self):
        self.assertEqual(canonical_url("https://EXAMPLE.org/a?utm_source=x&x=1#hi"),
                         "https://example.org/a?x=1")
        self.assertIsNone(parse_date("2026-12-19"))

    def test_rss_and_atom(self):
        feed = {"name": "A", "publisher": "A", "topic": "science"}
        rss = b"""<rss><channel><item><title>World news</title>
        <link>https://example.org/a</link><pubDate>Sat, 19 Dec 2026 08:00:00 GMT</pubDate>
        <description>&lt;p&gt;Some news&lt;/p&gt;</description></item></channel></rss>"""
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>World news</title>
        <link href="https://example.org/a"/><published>2026-12-19T08:00:00Z</published>
        <summary>Some news</summary></entry></feed>"""
        a, b = parse_feed(rss, feed, NOW, 10)[0], parse_feed(atom, feed, NOW, 10)[0]
        self.assertEqual(a.id, b.id)
        self.assertEqual(a.body, "Some news")
        self.assertEqual(a.topic_hint, "science")

    def test_clean_body(self):
        raw = (b"<html><body><nav>Menu</nav><article><h1>Flood rescue</h1>"
               b"<figure><figcaption>Photo caption</figcaption></figure>"
               b"<p>Rescue workers arrived in Brazil on Saturday after major flooding affected "
               b"several communities in the region. Local authorities said teams would provide "
               b"temporary shelter to displaced families during the coming days.</p>"
               b"<div class='advertisement'>Buy now</div>"
               b"<p>Emergency officials reported that the teams were working with local "
               b"volunteers to deliver supplies to isolated villages throughout the region.</p>"
               b"</article><footer>Copyright</footer></body></html>")
        body = extract_body(raw, "https://example.org/news")
        self.assertIn("Rescue workers", body)
        for unwanted in ("Photo caption", "Buy now", "Copyright", "<p>"):
            self.assertNotIn(unwanted, body)
        self.assertEqual(plain("&lt;p&gt;Hello&lt;/p&gt;"), "Hello")


class EditorialTests(unittest.TestCase):
    def setUp(self):
        self.a = article("Brazil flood rescue teams arrive", "A", "https://a.example/1")
        self.b = article("Brazil flood rescue teams arrive today", "B", "https://b.example/2")
        self.editor = Editorial(FakeModel(), "es", 3, now=NOW)

    def test_rank_profile_only_for_evaluation(self):
        from unittest.mock import Mock
        rank = Mock(wraps=FakeModel())
        verify = Mock(wraps=FakeModel("old"))
        editor = Editorial(verify, "es", 3, now=NOW, rank_model=rank)
        evaluation = editor.evaluate(self.a)
        self.assertIsNotNone(evaluation)
        verify.generate.assert_not_called()
        editor.verify(evaluation, [self.a, self.b])
        rank.generate.assert_called_once()
        verify.generate.assert_called_once()

    def test_backfill_accepts_low_score_candidates(self):
        """Regression test: backfill should accept candidates with score >= min_quota_importance."""
        editor = Editorial(FakeModel(), "es", 1, now=NOW)
        # Create candidate with score below min_importance but above min_quota_importance
        c1 = editor.evaluate(self.a)
        c1.score = 40
        c1.topic = "politics"
        # Build with quota that can't be filled by this candidate
        stories = editor.build(
            [self.a],
            [self.a],
            1,  # limit
            55,  # min_importance
            {"health": 1},  # quota for a topic not present
            35,  # min_quota_importance
            ranked=[c1],
        )
        # Backfill should accept the candidate despite low score
        self.assertEqual(len(stories), 1)
        self.assertEqual(stories[0].importance, 40)

    def test_contrast_dedup_and_title(self):
        stories = self.editor.build([self.a, self.b], [self.a, self.b], 5, 55, {})
        self.assertEqual(len(stories), 1)
        self.assertEqual(stories[0].verification, "corroborated")
        self.assertEqual(stories[0].headline, "Equipos de rescate llegan a Brasil")
        self.assertEqual(len(stories[0].source_notes), 2)

    def test_old_analysis_and_invented_quote_rejected(self):
        for model in (FakeModel("analysis"), FakeModel("old"), FakeModel(quote="Invented quotation")):
            editor = Editorial(model, "es", 3, now=NOW)
            self.assertIsNone(editor.evaluate(self.a))

    def test_shortlist_and_related(self):
        self.assertEqual(len(shortlist([self.a, self.b], 1)), 1)
        self.assertEqual(related_articles(self.a, [self.a, self.b], 3), [self.b])

    def test_database_round_trip(self):
        story = self.editor.verify(self.editor.evaluate(self.a), [self.a, self.b])
        with TemporaryDirectory() as directory:
            store = Store(str(Path(directory) / "test.sqlite3"))
            try:
                run_id = store.start("fake", "2026-12-19")
                store.save(run_id, [self.a, self.b], [story])
                self.assertTrue(store.completed_day("2026-12-19"))
                item = json.loads(json.dumps(store.export(run_id)))["stories"][0]
                self.assertEqual(item["title"], story.headline)
                self.assertEqual(item["source_title"], self.a.title)
                self.assertEqual(item["evidence"][1]["publisher"], "B")
                self.assertEqual(item["source_notes"][0]["kind"], "statement")
            finally:
                store.close()

    def test_review_only_when_no_contrast_was_attempted(self):
        from unittest.mock import Mock
        model = Mock(wraps=FakeModel())
        editor = Editorial(model, "es", 3, now=NOW)
        candidate = editor.evaluate(self.a)
        candidate.score = 48
        candidate.topic = "international_affairs"
        model.reset_mock()
        stories = editor.build([self.a], [self.a, self.b], 15, 55, {"health": 1}, 35,
                               ranked=[candidate])
        self.assertEqual(model.generate.call_count, 1)
        self.assertEqual(stories[0].verification, "corroborated")
        self.assertEqual(stories[0].development_quote, candidate.quote)
        self.assertEqual(stories[0].importance, 48)
        self.assertEqual(candidate.score, 48)

    def test_review_respects_threshold_and_reports_real_failure(self):
        from unittest.mock import Mock
        candidate = self.editor.evaluate(self.a)
        candidate.score = 48
        model = Mock()
        editor = Editorial(model, "es", 3, now=NOW)
        model.generate.return_value = {"importance": 54, "reason": "Alcance sectorial"}
        self.assertEqual(editor.build([], [self.a], 15, 55, {}, 35, ranked=[candidate]), [])
        model.generate.assert_called_once()
        candidate.score = 55
        model.generate.reset_mock()
        model.generate.return_value = {}
        with self.assertRaisesRegex(RuntimeError, "contraste válido"):
            editor.build([], [self.a], 15, 55, {}, 35, ranked=[candidate])
        model.generate.assert_called_once()

    def test_review_impact_when_no_candidates_pass_floor(self):
        """Review_impact should be called when no candidates pass the relative floor."""
        from unittest.mock import Mock
        candidate = self.editor.evaluate(self.a)
        candidate.score = 30  # Below min_quota_importance (35)
        model = Mock(wraps=FakeModel())
        editor = Editorial(model, "es", 3, now=NOW)
        # Build with empty ranked list to trigger review_impact
        stories = editor.build([self.a], [self.a, self.b], 15, 55, {}, 35, ranked=[candidate])
        # review_impact should have been called, which generates a story
        model.generate.assert_called()
        # The story should exist with the revised score from review_impact
        self.assertEqual(len(stories), 1)
        self.assertEqual(stories[0].importance, 82)

    def test_quota_prioritizes_topic(self):
        other = article("Brazil flood rescue teams arrive", "C", "https://c.example/3")
        class TopicModel(FakeModel):
            def generate(self, instruction, data, schema):
                result = super().generate(instruction, data, schema)
                if "importance" in schema["properties"] and data["id"] == other.id:
                    result.update(topic="health", importance=60)
                return result
        editor = Editorial(TopicModel(), "es", 3, now=NOW)
        stories = editor.build([self.a, other], [self.a, other], 1, 55, {"health": 1})
        self.assertEqual(stories[0].topic, "health")


if __name__ == "__main__":
    unittest.main()
