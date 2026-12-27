from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noticias.adapters.research import recognized_publisher
from noticias.services.podcast import (PodcastWriter, load_speakers, prepare_items,
                                       validate_lines, write_json_atomic, remove_spoken_ids,
                                       render_markdown, allocate_plans)

SPEAKERS = [{"id": "A", "name": "A", "personality": "Presenta"},
            {"id": "B", "name": "B", "personality": "Pregunta"}]
REPORT = {"run": {"id": 10}, "markets": [], "stories": [{
    "id": "s1", "title": "Nueva misión", "source_title": "New mission", "source": "NASA",
    "url": "https://nasa.gov/news", "body": "NASA anunció una misión.",
    "body_kind": "article_extract", "published_at": "2026-12-19",
    "summary": "NASA anunció una misión.", "topic": "science", "verification": "single_source",
    "source_notes": [], "same_event_ids": ["s1"], "evidence_ids": ["s1"],
    "evidence": [], "related_sources": []
}]}


class FakeModel:
    def generate(self, instruction, data, schema):
        props = schema["properties"]
        if "mode" in props:
            return {"mode": "context", "reason": "Requiere contexto", "needs_research": False, "query": ""}
        if "lines" in props:
            return {"lines": [
                {"speaker": "A", "text": "NASA anunció una misión.", "kind": "statement",
                 "source_ids": ["s1"], "stance": ""},
                {"speaker": "B", "text": "¿Qué sabemos?", "kind": "question",
                 "source_ids": [], "stance": ""}]}
        return {"approved": True, "issues": []}


class PodcastTests(unittest.TestCase):
    def test_editorial_budget_keeps_highest_priority_and_honors_override(self):
        items = [{"id": str(i)} for i in range(5)]
        plans = {str(i): {"mode": "context", "depth_priority": i * 20,
                          "needs_research": True} for i in range(5)}
        result = allocate_plans(items, plans, 0.6, brief_story_ids=["4"])
        self.assertEqual([key for key, plan in result.items() if plan["mode"] == "context"],
                         ["2", "3"])
        self.assertFalse(result["4"]["needs_research"])
        self.assertEqual(plans["4"]["mode"], "context")
        with self.assertRaises(ValueError):
            allocate_plans(items, plans, 0.6, brief_story_ids=["missing"])

    def test_editorial_budget_accounts_for_reused_segments(self):
        items = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
        plans = {"b": {"mode": "context"}, "c": {"mode": "brief"}}
        result = allocate_plans(items, plans, 0.6, reused=[{"mode": "context"}])
        self.assertEqual(result["b"]["mode"], "brief")

    def test_planner_receives_editorial_importance(self):
        report = {"stories": [{**REPORT["stories"][0], "importance": 42,
                               "importance_reason": "Resultado deportivo de alcance limitado"}]}
        item = prepare_items(report)[0]
        self.assertEqual(item["importance"], 42)
        self.assertEqual(item["importance_reason"], "Resultado deportivo de alcance limitado")

    def test_brief_allows_one_speaker_and_explanation(self):
        lines = [{"speaker": "A", "text": "La NASA anunció una misión. Estudiará Marte.",
                  "kind": "statement", "source_ids": ["s1"], "stance": ""}]
        self.assertEqual(validate_lines(lines, SPEAKERS, {"s1": {}}, "brief", 7), lines)

    def test_generate_and_export(self):
        writer = PodcastWriter(FakeModel(), SPEAKERS, {"max_lines": 7, "max_research_queries": 0})
        episode = writer.generate(REPORT, 2)
        self.assertEqual(episode["run_id"], 10)
        self.assertEqual(episode["segments"][0]["lines"][1]["speaker"], "B")
        self.assertNotIn("personality", episode["speakers"][0])
        self.assertEqual(episode["sources"]["s1"]["source"], "NASA")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "podcast.json"
            write_json_atomic(str(path), episode)
            self.assertTrue(path.exists())

    def test_reject_unknown_speakers_and_sources(self):
        line = {"speaker": "unknown", "text": "Texto", "kind": "fact",
                "source_ids": ["s1"], "stance": ""}
        with self.assertRaises(ValueError):
            validate_lines([line], SPEAKERS, {"s1": {}}, "brief", 7)
        line.update(speaker="A", source_ids=["missing"])
        with self.assertRaises(ValueError):
            validate_lines([line], SPEAKERS, {"s1": {}}, "brief", 7)

    def test_debate_needs_two_positions(self):
        line = {"speaker": "A", "text": "Una postura", "kind": "statement",
                "source_ids": ["s1"], "stance": "primera"}
        with self.assertRaises(ValueError):
            validate_lines([line], SPEAKERS, {"s1": {}}, "debate", 7)

    def test_recognized_domains(self):
        sources = {"bbc.com": "BBC"}
        self.assertEqual(recognized_publisher("https://www.bbc.com/news", sources), "BBC")
        self.assertIsNone(recognized_publisher("https://bbc.com.example/news", sources))

    def test_resume_reuses_reviewed_segments(self):
        writer = PodcastWriter(FakeModel(), SPEAKERS, {"max_lines": 7, "max_research_queries": 0})
        previous = writer.generate(REPORT, 1)
        class NoCalls:
            def generate(self, *args):
                raise AssertionError("No debería regenerar un segmento válido")
        writer = PodcastWriter(NoCalls(), SPEAKERS, {"max_lines": 7, "max_research_queries": 0})
        result = writer.generate(REPORT, 2, previous=previous)
        self.assertEqual(result["segments"], previous["segments"])
        self.assertEqual(result["episode_id"], 2)

    def test_documented_debate_requires_literal_quotes(self):
        class Positions:
            def generate(self, instruction, data, schema):
                if "opposed" in schema["properties"]:
                    return {"opposed": True, "reason": "Posturas opuestas"}
                return {"positions": [
                    {"source_id": "S1", "attributed_to": "A", "position": "A favor",
                     "quote": "The proposal should be approved."},
                    {"source_id": "S1", "attributed_to": "B", "position": "En contra",
                     "quote": "The proposal should be rejected."}]}
        item = {"title": "Propuesta", "sources": {"s1": {
            "id": "s1", "body": "The proposal should be approved. The proposal should be rejected."}}}
        writer = PodcastWriter(Positions(), SPEAKERS, {"max_lines": 7})
        self.assertEqual(len(writer.documented_positions(item)), 2)
        item["sources"]["s1"]["body"] = "The proposal should be approved."
        self.assertEqual(writer.documented_positions(item), [])

    def test_spoken_ids_are_removed(self):
        lines = [{"text": "Se anunció una misión (s1).", "source_ids": ["s1"]}]
        remove_spoken_ids(lines, {"s1": {}})
        self.assertEqual(lines[0]["text"], "Se anunció una misión.")
        self.assertEqual(lines[0]["source_ids"], ["s1"])

    def test_research_is_requested_when_needed(self):
        class ResearchModel(FakeModel):
            def generate(self, instruction, data, schema):
                if "mode" in schema["properties"]:
                    return {"mode": "context", "reason": "Falta contexto",
                            "needs_research": True, "query": "NASA new mission background"}
                return super().generate(instruction, data, schema)

        class Research:
            def search(self, query, excluded):
                return [{"id": "extra", "source": "NASA", "url": "https://nasa.gov/extra",
                         "title": "Background", "body": "Contexto"}]

        writer = PodcastWriter(ResearchModel(), SPEAKERS,
                               {"max_lines": 7, "max_research_queries": 1}, Research())
        episode = writer.generate(REPORT, 3)
        self.assertEqual(episode["research"][0]["source_ids"], ["extra"])
        self.assertIn("extra", episode["sources"])

    def test_speakers_loaded_from_document(self):
        speakers = load_speakers("config/personajes/legacy.toml")
        self.assertEqual(len(speakers), len({s["id"] for s in speakers}))
        self.assertTrue(all(s["personality"] for s in speakers))


if __name__ == "__main__":
    unittest.main()
