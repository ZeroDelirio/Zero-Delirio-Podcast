import unittest
from pathlib import Path

from noticias.adapters.audio import build_job
from noticias.services.delivery import extract_delivery


class DeliveryTests(unittest.TestCase):
    def test_tags_are_separate_from_verified_words(self):
        self.assertEqual(extract_delivery("[Sigh] Hoy seguimos."), ("Hoy seguimos.", "[Sigh]"))
        episode = {"segments": [{"story_id": "a", "lines": [
            {"speaker": "A", "text": "¿Qué sabemos?", "delivery": "[Question-ah]", "emotion": "惊讶"}]}]}
        speakers = [{"id": "A", "voice_description": "Voz", "voice_reference_text": "Hola"}]
        job = build_job(episode, speakers, {"source": "s", "model": "m", "device": "cpu",
                        "voices": "v"}, Path("/tmp/out"))
        self.assertEqual(job["lines"][0]["delivery"], "[Question-ah]")
        self.assertEqual(job["lines"][0]["emotion"], "惊讶")
        self.assertNotIn("[Question-ah]", job["lines"][0]["text"])
