import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

from noticias.adapters.audio import build_job, digest
from noticias.models import Article, Story
from noticias.services.dedup import deduplicate_stories
from noticias.services.episode_format import format_episode
from noticias.services.production import produce, resume_pending
from noticias.services.speech_text import spoken_text
from noticias.services.storage import Store
from noticias.services.podcast import load_speakers, add_sports_details
from noticias.config import load_config
from noticias.services.progress import Progress
from noticias.services.diagnostics import feedback
from noticias.services.reader_context import prepare_reader_context
from noticias.services.voice_panel import latest_dialogue


class RefinementTests(unittest.TestCase):
    def test_numeric_separators(self):
        for value in ("7,000", "7.000", "7 000", "7\u202f000"):
            self.assertEqual(spoken_text(value), "siete mil")
        for value in ("1,234.56", "1.234,56"):
            self.assertEqual(spoken_text(value), "mil doscientos treinta y cuatro coma cinco seis")
        self.assertEqual(spoken_text("0,125 %"), "cero coma uno dos cinco por ciento")
        self.assertEqual(spoken_text("-1,9 %"), "menos uno coma nueve por ciento")

    def test_duplicate_preserves_sources(self):
        def story(id, title):
            article = Article(id, "https://example.org/" + id, title, title, "article_extract",
                              id, id, "2026-03-19", "2026-03-19")
            return Story(article, 70, "", title, "2026-03-19", "single_source", "",
                         headline=title, same_event_ids=[id],
                         source_notes=[{"source_id": id, "statement": title}])
        a = story("a", "Protestas en Tel Aviv")
        b = story("b", "Netanyahu insta a protestas en Tel Aviv")
        model = Mock()
        model.generate.return_value = {"pairs": [{"left": "a", "right": "b", "reason": "Mismo suceso"}]}
        result = deduplicate_stories([a, b], model)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].related[0].id, "b")
        self.assertEqual(len(result[0].source_notes), 2)

    def test_reader_transition_belongs_to_incoming_story(self):
        model = Mock()
        model.generate.return_value = {"notes": [{"story": "N1", "context": "Contexto",
            "relevance": "Importa", "transition": "el estudio lunar",
            "evidence": [{"field": "context", "source_id": "S1", "quote": "El estudio lunar publica sus resultados"}]}]}
        notes = prepare_reader_context(model, [{"id": "b", "title": "Estudio lunar", "summary": "Un estudio.",
            "sources": {"doc": {"body": "El estudio lunar publica sus resultados."}}, "source_notes": []}])
        self.assertEqual(notes["b"]["source_ids"], ["doc"])
        episode = {"created_at": "2026-03-19T10:00:00+00:00", "segments": [
            {"story_id": "a", "lines": [{"speaker": "A", "text": "Primera."}]},
            {"story_id": "b", "topic": "science", "transition_draft": notes["b"]["transition"],
             "lines": [{"speaker": "B", "text": "Segunda."}]}]}
        format_episode(episode, {})
        self.assertNotIn("transition", episode["segments"][0])
        self.assertEqual(episode["segments"][1]["transition"]["text"], "Ciencia")
        format_episode(episode, {})
        self.assertEqual(episode["segments"][1]["transition"]["text"], "Ciencia")

    def test_diagnostic_retains_feedback_across_resume(self):
        with TemporaryDirectory() as tmp:
            store = Store(str(Path(tmp) / "db.sqlite"))
            try:
                run = store.start("test")
                progress = Progress(store, run)
                with progress.stage("rank"):
                    feedback("Evaluación editorial", result="Prueba")
                resumed = Progress.resume(store, run)
                with self.assertRaises(ValueError):
                    with resumed.stage("audio"):
                        raise ValueError("Síntesis fallida")
                diagnostic = (Path(tmp) / "diagnostics" / f"run-{run}.md").read_text()
                self.assertIn("Evaluación editorial", diagnostic)
                self.assertIn("Síntesis fallida", diagnostic)
                self.assertIn("audio · failed", diagnostic)
            finally:
                store.close()

    def test_reader_context_discards_unmatched_quotes(self):
        model = Mock()
        model.generate.return_value = {"notes": [{"story": "N1", "context": "Dato inventado",
            "relevance": "Relevancia", "transition": "Pasamos a", "evidence": [
                {"field": "context", "source_id": "S1", "quote": "Esta cita no existe en el documento"}]}]}
        notes = prepare_reader_context(model, [{"id": "a", "title": "Una noticia", "summary": "Resumen",
            "sources": {"doc": {"body": "El texto original contiene otra información."}}}])
        self.assertEqual(notes["a"]["context"], "")
        self.assertEqual(notes["a"]["relevance"], "")
        self.assertEqual(notes["a"]["transition"], "")

    def test_sports_adds_documented_discipline_and_city_once(self):
        item = {"topic": "international_sports", "sources": {"s": {
            "title": "Combate internacional", "body": "The boxing match took place in Belfast."}}}
        plan = {"sport": "boxeo", "sport_quote": "The boxing match took place in Belfast.",
                "city": "Belfast", "city_quote": "The boxing match took place in Belfast.",
                "widely_known": False}
        lines = [{"text": "El campeón retuvo el título.", "source_ids": ["s"]}]
        add_sports_details(item, plan, lines)
        add_sports_details(item, plan, lines)
        self.assertNotIn("Es una competición", lines[0]["text"])
        self.assertEqual(lines[0]["text"].count("Belfast"), 1)
        plan["city"] = "Madrid"
        other = [{"text": "El campeón retuvo el título.", "source_ids": ["s"]}]
        add_sports_details(item, plan, other)
        self.assertNotIn("Madrid", other[0]["text"])

    def test_voice_panel_reads_saved_dialogue_without_export(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Store(str(root / "db.sqlite"))
            try:
                run = store.start("test")
                episode = store.start_podcast(run)
                segments = [{"story_id": "s", "lines": [{"speaker": "A", "text": "Hola"}]}]
                store.finish_podcast(episode, {"segments": segments})
                config = {"app": {"database": str(root / "db.sqlite")},
                          "podcast": {"output": str(root / "missing.json")}}
                self.assertEqual(latest_dialogue(config, "A"), segments)
            finally:
                store.close()

    def test_compact_production_and_resume(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = load_config("config.toml")
            config["app"]["database"] = str(root / "db.sqlite")
            config["audio"].update(output=str(root / "episodes"), work=str(root / "work"))
            config["publishing"].update(directory=str(root / "public"))
            store = Store(config["app"]["database"])
            try:
                run = store.start("test")
                Progress(store, run)
                store.finish_run(run)
                eid = store.start_podcast(run)
                episode = {"run_id": run, "episode_id": eid, "created_at": "2026-03-19T10:00:00+00:00",
                           "segments": [{"story_id": "a", "title": "Una noticia",
                                         "lines": [{"speaker": "Inter_1", "text": "Hay 7,000 casos."}]}],
                           "sources": {}}
                format_episode(episode, {"run": {"started_at": episode["created_at"]}}, "Una noticia")
                store.finish_podcast(eid, episode)
                def render(ep, speakers, audio_config, work, progress):
                    work.mkdir(parents=True, exist_ok=True)
                    (work / "master.wav").write_bytes(b"wav")
                    (work / "episode.mp3").write_bytes(b"mp3")
                    return {"master": str(work / "master.wav"), "mp3": str(work / "episode.mp3"),
                            "job_sha256": digest(build_job(ep, speakers, audio_config, work.resolve())),
                            "lines": [1]}
                with (
                    patch("noticias.services.production.make_model") as make_model,
                    patch("noticias.services.production.render_episode", side_effect=render) as renderer,
                ):
                    produce(config, store, run)
                    resume_pending(config, store, run)
                    self.assertEqual(renderer.call_count, 1)
                    make_model.return_value.release.assert_called_once_with()
                output = root / "episodes" / f"run-{run}-episode-{eid}"
                self.assertEqual({p.suffix for p in output.iterdir()}, {".mp3", ".json", ".txt"})
                self.assertFalse((root / "work" / output.name).exists())
            finally:
                store.close()
