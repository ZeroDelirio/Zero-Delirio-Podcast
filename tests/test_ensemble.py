from unittest import TestCase
from unittest.mock import Mock
from noticias.services.ensemble import add_interactions


class EnsembleTests(TestCase):
    def test_two_exchanges_with_allowed_humor(self):
        speakers = [{"id": "a", "name": "Jordi"}, {"id": "b", "name": "Valeria"}]
        segments = [{"title": str(i), "lines": [{"speaker": "a", "text": "Dato"}]} for i in range(2)]
        model = Mock()
        model.generate.return_value = {"exchanges": [
            {"index": str(i), "first": "a", "second": "b", "question": "¿Qué dices, Valeria?",
             "reply": "Vamos al grano, Jordi.", "humor": i == 1} for i in range(2)]}
        self.assertEqual(add_interactions(segments, speakers, model), [])
        self.assertEqual([len(s["lines"]) for s in segments], [3, 3])
        self.assertEqual(segments[1]["lines"][-1]["kind"], "humor")

    def test_rejects_unavailable_interactions(self):
        model = Mock()
        model.generate.return_value = {"exchanges": []}
        self.assertTrue(add_interactions([{"title": "A", "lines": []}, {"title": "B", "lines": []}], [{"id": "a", "name": "Valeria"},
                                                   {"id": "b", "name": "Jordi"}], model))
