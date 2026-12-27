import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from noticias.adapters.audio import build_job
from noticias.adapters.publishing import publish
from noticias.adapters.quality_worker import tokens, word_error
from noticias.services.episode_format import clean_title, format_episode, valid_title
from noticias.services.episode_notes import build_notes, concise_summary, finalize_episode, market_summary


class EpisodeFormatTests(unittest.TestCase):
    def setUp(self):
        self.episode = {
            "episode_id": 2, "run_id": 1, "created_at": "2026-03-19T23:30:00+00:00",
            "segments": [
                {"story_id": "a", "title": "Bancos y tipos", "topic": "economy",
                 "lines": [{"speaker": "A", "text": "Bajaron los tipos.", "source_ids": ["a"]}]},
                {"story_id": "b", "title": "Nuevo estudio", "topic": "science",
                 "lines": [{"speaker": "B", "text": "Se publicó el estudio.", "source_ids": ["b"]}]}
            ],
            "sources": {"a": {"source": "Banco", "url": "https://example.org/a"},
                        "b": {"source": "Instituto", "url": "https://example.org/b"}}}
        self.report = {"run": {"started_at": "2026-03-19T23:30:00+00:00"},
                       "stories": [{"id": "a", "summary": "El banco redujo los tipos."},
                                   {"id": "b", "summary": "Un instituto publicó un estudio."}]}

    def test_timezone_and_ordered_audio(self):
        format_episode(self.episode, self.report, "Tipos y ciencia")
        self.assertIn("viernes, 20 de marzo de 2026", self.episode["presentation"]["text"])
        self.assertNotIn("transition", self.episode["segments"][0])
        self.assertEqual("Ciencia", self.episode["segments"][1]["transition"]["text"])
        speakers = [{"id": s, "voice_description": "Voz", "voice_reference_text": "Hola"} for s in ("A", "B")]
        job = build_job(self.episode, speakers, dict(source="s", model="m", device="cpu", voices="v"), Path("/tmp"))
        self.assertEqual([x["story_id"] for x in job["lines"]],
                         ["__presentation__", "a", "b", "b", "__farewell__"])

    def test_title_and_documentary_notes(self):
        self.assertEqual(clean_title('Tipos: ciencia / mercados'), "Tipos ciencia mercados")
        self.assertFalse(valid_title(" ".join(["palabra"] * 20)))
        format_episode(self.episode, self.report, "Tipos y ciencia")
        notes = build_notes(self.episode, self.report)
        self.assertIn("El banco redujo los tipos. [1]", notes)
        self.assertIn("1. Instituto", notes)
        self.assertNotIn("Bajaron los tipos.", notes)

    def test_named_files_and_feed(self):
        format_episode(self.episode, self.report, "Tipos y ciencia")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.wav").write_bytes(b"wav")
            (root / "a.mp3").write_bytes(b"mp3")
            audio = finalize_episode(root, self.episode, self.report,
                                     {"master": str(root / "a.wav"), "mp3": str(root / "a.mp3")})
            self.assertEqual(Path(audio["notes"]).stem, Path(audio["mp3"]).stem)
            config = dict(provider="local", directory=str(root / "public"), public_base_url="",
                          title="Noticias", description="Diario", language="es")
            publish(config, self.episode, audio, self.episode["created_at"])
            item = ET.parse(root / "public/feed.xml").find("./channel/item")
            self.assertEqual(item.findtext("title"), "Tipos y ciencia")
            self.assertEqual(item.find("enclosure").get("url").split("/")[-1], "Tipos%20y%20ciencia.mp3")

    def test_quality_word_errors(self):
        self.assertEqual(tokens("Subió 2 %"), tokens("Subió dos por ciento"))
        self.assertEqual(word_error(["uno", "dos"], ["uno"]), 0.5)

    def test_summary_keeps_abbreviations_and_market_data(self):
        self.assertEqual(concise_summary("El Congreso de EE. UU. aprobó la ley. Otro asunto."),
                         "El Congreso de EE. UU. aprobó la ley.")
        text = market_summary([{"symbol": "TEST", "name": "Índice", "change_pct": 1.2,
                                "breadth": {"direction": "up"},
                                "movers": [{"symbol": "ABC", "name": "Empresa", "change_pct": 2.5}]}])
        self.assertIn("1,20 %", text)
        self.assertNotIn("2,50 %", text)
        self.assertNotIn("puntos", text)
