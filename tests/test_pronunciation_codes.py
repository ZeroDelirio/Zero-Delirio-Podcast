from unittest import TestCase
from noticias.services.speech_text import spoken_text


class CodePronunciationTests(TestCase):
    def test_code_and_number(self):
        self.assertIn("ka hache ciento uno", spoken_text("El código KH-101 indica 43 casos."))
        self.assertIn("cuarenta y tres", spoken_text("43 casos"))

    def test_spanish_name(self):
        self.assertNotIn("RSF", spoken_text("Las RSF anunciaron una retirada."))
