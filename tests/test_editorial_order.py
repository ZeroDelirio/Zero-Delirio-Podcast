import unittest
from unittest.mock import Mock

from noticias.services.characters import editorial_profiles
from noticias.services.news_order import order_news
from noticias.services.podcast import load_speakers


class EditorialOrderTests(unittest.TestCase):
    def test_new_voice_profiles_match_bible(self):
        voices = load_speakers("config/personajes/voces.toml")
        profiles = editorial_profiles(voices, "config/personajes/biblia.md")
        self.assertEqual(len(profiles), 5)
        self.assertTrue(all(p["personality"] for p in profiles))
        self.assertNotIn("voice_description", profiles[0])

    def test_order_and_curiosity(self):
        items = [{"id": str(i), "title": str(i), "summary": "", "topic": topic}
                 for i, topic in enumerate(("economy", "other", "science", "other", "other", "other"))]
        model = Mock()
        model.generate.return_value = {"items": [
            {"id": "N1", "block": "economy"}, {"id": "N2", "block": "curious"},
            {"id": "N3", "block": "science_technology"}, {"id": "N4", "block": "asia"},
            {"id": "N5", "block": "europe"}, {"id": "N6", "block": "north_america"}]}
        self.assertEqual([x["id"] for x in order_news(items, model)], ["4", "5", "3", "2", "0", "1"])
