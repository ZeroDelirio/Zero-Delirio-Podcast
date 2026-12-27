import unittest

from noticias.adapters.quality_worker import tokens, word_error
from noticias.services.podcast import conservative_line


class RecoveryRuleTests(unittest.TestCase):
    def test_environment_spelling_does_not_reject_audio(self):
        self.assertEqual(word_error(tokens("Seguimos con el medioambiente."),
                                    tokens("Seguimos con el medio ambiente.")), 0)

    def test_different_numbers_still_fail(self):
        self.assertNotEqual(tokens("516 ataques en 24 horas"), tokens("516 ataques en total"))

    def test_conflict_fallback_attributes_both_sources(self):
        item = {"verification": "conflicting", "title": "Cifras distintas",
                "sources": {"a": {"id": "a", "source": "BBC"}, "b": {"id": "b", "source": "NPR"}},
                "source_notes": [{"source_id": "a", "statement": "Se registraron 43 heridos"},
                                 {"source_id": "b", "statement": "Se registraron 29 heridos"}]}
        line = conservative_line(item, "Inter_1")
        self.assertIn("Según BBC", line["text"])
        self.assertIn("Según NPR", line["text"])
        self.assertEqual(line["source_ids"], ["a", "b"])
