import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from noticias.adapters.audio import build_job
from noticias.adapters.publishing import publish
from noticias.services.production import produce, resume_pending
from noticias.services.progress import Progress, read_status
from noticias.services.speech_text import spoken_text
from noticias.services.storage import Store


class SpeechTests(unittest.TestCase):
    def test_numbers_and_dates(self):
        self.assertEqual(spoken_text("Cayó -1,9 %."), "Cayó menos uno coma nueve por ciento.")
        self.assertEqual(spoken_text("Cerró en 4.850 puntos."), "Cerró en cuatro mil ochocientos cincuenta puntos.")
        self.assertIn("diecinueve de marzo", spoken_text("Fecha 2026-03-19"))
        self.assertEqual(spoken_text("Subió 1.9%"), "Subió uno coma nueve por ciento")

    def test_job_preserves_speaker_and_source_text(self):
        episode = {"segments": [{"story_id": "s1", "lines": [
            {"speaker": "A", "text": "Subió 2 %."}]}]}
        speakers = [{"id": "A", "voice_description": "Voz", "voice_reference_text": "Hola"}]
        config = {"source": "/src", "model": "/model", "device": "cuda:0", "voices": "/voices"}
        job = build_job(episode, speakers, config, Path("/tmp/out"))
        self.assertEqual(job["lines"][0]["text"], "Subió dos por ciento.")
        self.assertEqual(job["lines"][0]["story_id"], "s1")
        self.assertEqual(episode["segments"][0]["lines"][0]["text"], "Subió 2 %.")


class PublicationTests(unittest.TestCase):
    def test_staged_feed_and_webdav_order(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "audio.mp3"
            audio.write_bytes(b"test audio")
            episode = {"run_id": 1, "episode_id": 2}
            config = {"provider": "local", "directory": str(root / "public"),
                      "public_base_url": "", "title": "Noticias", "description": "Diario",
                      "language": "es", "webdav_url": "https://host.example/podcast"}
            result = publish(config, episode, {"mp3": str(audio)}, "2026-03-19T08:00:00+00:00")
            self.assertEqual(result["status"], "staged")
            self.assertEqual(len(ET.parse(root / "public/feed.xml").findall("./channel/item")), 1)
            config.update(provider="webdav", public_base_url="https://host.example/podcast")
            with patch("noticias.adapters.publishing.webdav_put") as put:
                result = publish(config, episode, {"mp3": str(audio)}, "2026-03-19T08:00:00+00:00")
            self.assertEqual(result["status"], "published")
            self.assertEqual([call.args[1] for call in put.call_args_list],
                             ["episodio-1-2.mp3", "feed.xml"])
            item = ET.parse(root / "public/feed.xml").find("./channel/item")
            self.assertEqual(item.find("enclosure").get("url"),
                             "https://host.example/podcast/episodio-1-2.mp3")

    def test_resume_reuses_audio_and_republishes_after_configuration_change(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Store(str(root / "db.sqlite"))
            run = store.start("test", "2026-03-19")
            Progress(store, run)
            store.finish_run(run)
            ep = store.start_podcast(run)
            episode = {"run_id": run, "episode_id": ep, "created_at": "2026-03-19T08:00:00+00:00",
                       "segments": [{"story_id": "s1", "lines": [{"speaker": "A", "text": "Hola"}]}]}
            store.finish_podcast(ep, episode)
            config = {"audio": {"enabled": True, "output": str(root / "episodes")},
                      "podcast": {"speakers_file": "config/personajes/legacy.toml"},
                      "model": {"provider": "test"},
                      "publishing": {"provider": "local", "directory": str(root / "public"),
                                     "public_base_url": "", "title": "Noticias",
                                     "description": "Diario", "language": "es"}}
            def fake_render(episode, speakers, audio_config, directory, progress):
                directory.mkdir(parents=True, exist_ok=True)
                master, mp3 = directory / "episode.wav", directory / "episode.mp3"
                master.write_bytes(b"wav")
                mp3.write_bytes(b"mp3")
                return {"master": str(master), "mp3": str(mp3), "lines": [1]}
            with patch("noticias.services.production.render_episode", side_effect=fake_render) as render:
                # The renderer normally writes its own manifest.
                def render_with_manifest(*args):
                    result = fake_render(*args)
                    (args[3] / "audio.json").write_text(json.dumps(result))
                    return result
                render.side_effect = render_with_manifest
                self.assertEqual(produce(config, store, run)["status"], "staged")
                self.assertEqual(resume_pending(config, store, run)["status"], "staged")
                config["publishing"]["public_base_url"] = "https://host.example"
                self.assertEqual(resume_pending(config, store, run)["status"], "prepared")
                self.assertEqual(render.call_count, 1)
            self.assertEqual(next(s for s in read_status(str(root / "db.sqlite"), run)["stages"]
                                  if s["stage"] == "publish")["status"], "warning")
            store.close()

    def test_new_run_appends_item_and_preserves_previous(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "audio.mp3"
            audio.write_bytes(b"test audio")
            config = {"provider": "local", "directory": str(root / "public"),
                      "public_base_url": "", "title": "Noticias", "description": "Diario",
                      "language": "es"}
            first = publish(config, {"run_id": 1, "episode_id": 2, "episode_title": "Primera edición"},
                            {"mp3": str(audio)}, "2026-03-19T08:00:00+00:00")
            second = publish(config, {"run_id": 2, "episode_id": 3, "episode_title": "Segunda edición"},
                             {"mp3": str(audio)}, "2026-03-20T08:00:00+00:00")
            self.assertEqual(first["status"], "staged")
            self.assertEqual(second["status"], "staged")
            items = ET.parse(root / "public/feed.xml").findall("./channel/item")
            self.assertEqual(len(items), 2)
            self.assertEqual({item.findtext("guid") for item in items},
                             {"urn:noticias:episode:1", "urn:noticias:episode:2"})
            self.assertTrue((root / "public/Primera edición.mp3").is_file())
            self.assertTrue((root / "public/Segunda edición.mp3").is_file())
            self.assertEqual(sorted(path.name for path in (root / "public/items").glob("*.json")),
                             ["1-2.json", "2-3.json"])

    def test_same_title_in_different_runs_keeps_distinct_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "audio.mp3"
            audio.write_bytes(b"test audio")
            config = {"provider": "local", "directory": str(root / "public"),
                      "public_base_url": "", "title": "Noticias", "description": "Diario",
                      "language": "es"}
            episode = {"run_id": 1, "episode_id": 2, "episode_title": "Noticias del día"}
            publish(config, episode, {"mp3": str(audio)}, "2026-03-19T08:00:00+00:00")
            publish(config, dict(episode, run_id=2, episode_id=3), {"mp3": str(audio)},
                    "2026-03-20T08:00:00+00:00")
            self.assertTrue((root / "public/Noticias del día.mp3").is_file())
            self.assertTrue((root / "public/Noticias del día - 2.mp3").is_file())
            items = ET.parse(root / "public/feed.xml").findall("./channel/item")
            self.assertEqual(len(items), 2)
            self.assertEqual(len({item.find("enclosure").get("url") for item in items}), 2)
            metadata = json.loads((root / "public/items/2-3.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["filename"], "Noticias del día - 2.mp3")


if __name__ == "__main__":
    unittest.main()
